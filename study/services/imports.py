from __future__ import annotations

import csv
import io
import logging
import re
import shutil
import stat
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from urllib.parse import unquote

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from study.models import Category, ChoiceOption, FillBlank, ImportBatch, Question, QuestionType, Tag
from study.services.images import (
    ImageUploadError,
    delete_media_url,
    save_local_image,
    validate_image_path,
)
from study.services.presentation import plain_excerpt

logger = logging.getLogger(__name__)

OPTION_LABELS = "ABCDEF"
IMAGE_REF_RE = re.compile(r"(!\[[^\]]*\]\(\s*)(<[^>]+>|[^)\s]+)(\s*[^)]*\))")
MAX_ERRORS = 200
MAX_ZIP_ENTRIES = 20_000

HEADER_NAMES = [
    "题型",
    "题干",
    "选项A",
    "选项B",
    "选项C",
    "选项D",
    "选项E",
    "选项F",
    "答案",
    "参考答案",
    "解析",
    "分类",
    "标签",
]
HEADER_SET = set(HEADER_NAMES)
HEADER_ALIASES = {
    "类型": "题型",
    "题目": "题干",
    "问题": "题干",
    "正确答案": "答案",
    "参考回答": "参考答案",
    "讲解": "解析",
    "答案解析": "解析",
    "类别": "分类",
    "科目": "分类",
    "知识点": "标签",
}
TYPE_ALIASES = {
    "单选题": QuestionType.SINGLE,
    "单选": QuestionType.SINGLE,
    "single": QuestionType.SINGLE,
    "多选题": QuestionType.MULTIPLE,
    "多选": QuestionType.MULTIPLE,
    "multiple": QuestionType.MULTIPLE,
    "判断题": QuestionType.TRUE_FALSE,
    "判断": QuestionType.TRUE_FALSE,
    "true_false": QuestionType.TRUE_FALSE,
    "tf": QuestionType.TRUE_FALSE,
    "填空题": QuestionType.FILL,
    "填空": QuestionType.FILL,
    "fill": QuestionType.FILL,
    "简答题": QuestionType.SHORT,
    "简答": QuestionType.SHORT,
    "short": QuestionType.SHORT,
}
TRUE_VALUES = {"对", "正确", "是", "t", "true", "yes", "y", "1", "√"}
FALSE_VALUES = {"错", "错误", "否", "f", "false", "no", "n", "0", "×"}


class ImportPackageError(ValueError):
    """A file-level import problem that prevents parsing the package."""


@dataclass
class OptionData:
    label: str
    text: str
    is_correct: bool


@dataclass
class ParsedQuestion:
    row: int
    type: str
    stem: str
    explanation: str
    reference_answer: str
    tf_answer: str
    category: str
    tags: list[str]
    options: list[OptionData] = field(default_factory=list)
    blanks: list[str] = field(default_factory=list)


@dataclass
class ParsedImport:
    staging_dir: Path
    source_path: Path
    questions: list[ParsedQuestion]
    errors: list[dict]
    total_rows: int
    summary: dict

    @property
    def base_dir(self) -> Path:
        return self.source_path.parent.resolve()

    @property
    def error_count(self) -> int:
        return len(self.errors)


def staging_dir_for(batch_id) -> Path:
    root = settings.IMPORT_STAGING_ROOT.resolve()
    path = (root / str(batch_id)).resolve()
    if not path.is_relative_to(root) or path == root:
        raise ImportPackageError("导入暂存目录无效。")
    return path


def remove_staging(batch_id) -> None:
    path = staging_dir_for(batch_id)
    shutil.rmtree(path, ignore_errors=True)


def cleanup_stale_previews(user=None) -> int:
    cutoff = timezone.now() - timedelta(hours=settings.IMPORT_PREVIEW_TTL_HOURS)
    queryset = ImportBatch.objects.filter(
        status=ImportBatch.Status.PREVIEW,
        created_at__lt=cutoff,
    )
    if user is not None:
        queryset = queryset.filter(user=user)
    stale_ids = []
    for batch in queryset.only("id"):
        remove_staging(batch.id)
        stale_ids.append(batch.id)
    if stale_ids:
        ImportBatch.objects.filter(id__in=stale_ids).update(status=ImportBatch.Status.CANCELLED)
    return len(stale_ids)


def _save_uploaded_file(uploaded_file, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("wb") as target:
        for chunk in uploaded_file.chunks():
            target.write(chunk)


def _extract_zip(package_path: Path, destination: Path) -> None:
    try:
        with zipfile.ZipFile(package_path) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                raise ImportPackageError("压缩包内的文件数量过多。")
            total_size = 0
            for info in infos:
                if info.is_dir():
                    continue
                if info.flag_bits & 0x1:
                    raise ImportPackageError("压缩包包含加密文件，无法导入。")
                if stat.S_ISLNK(info.external_attr >> 16):
                    raise ImportPackageError("压缩包包含符号链接，无法导入。")
                total_size += max(0, info.file_size)
                if total_size > settings.IMPORT_MAX_UNCOMPRESSED_SIZE:
                    raise ImportPackageError("压缩包解压后的体积超过上限。")

                raw_name = info.filename.replace("\\", "/")
                parts = [part for part in raw_name.split("/") if part not in {"", "."}]
                if not parts or any(part == ".." or ":" in part for part in parts):
                    raise ImportPackageError("压缩包内存在不安全的文件路径。")
                if parts[0] == "__MACOSX" or parts[-1] == ".DS_Store" or parts[-1].startswith("._"):
                    continue
                target = destination.joinpath(*parts).resolve()
                if not target.is_relative_to(destination.resolve()):
                    raise ImportPackageError("压缩包内存在不安全的文件路径。")
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as source, target.open("wb") as target_file:
                    shutil.copyfileobj(source, target_file)
    except zipfile.BadZipFile as exc:
        raise ImportPackageError("压缩包无法读取，请确认是有效的 zip 文件。") from exc
    except RuntimeError as exc:
        raise ImportPackageError("压缩包无法解压，请重新打包后再试。") from exc


def stage_upload(uploaded_file, batch_id) -> Path:
    destination = staging_dir_for(batch_id)
    if destination.exists():
        shutil.rmtree(destination, ignore_errors=True)
    destination.mkdir(parents=True, exist_ok=True)
    try:
        if uploaded_file.size and uploaded_file.size > settings.IMPORT_MAX_UPLOAD_SIZE:
            limit_mb = settings.IMPORT_MAX_UPLOAD_SIZE // (1024 * 1024)
            raise ImportPackageError(f"导入文件不能超过 {limit_mb} MB。")
        suffix = Path(uploaded_file.name or "").suffix.lower()
        if suffix == ".zip":
            package_path = destination / "package.zip"
            _save_uploaded_file(uploaded_file, package_path)
            _extract_zip(package_path, destination)
            package_path.unlink(missing_ok=True)
        elif suffix in {".xlsx", ".csv"}:
            _save_uploaded_file(uploaded_file, destination / f"source{suffix}")
        elif suffix == ".xls":
            raise ImportPackageError("不支持旧版 .xls，请先另存为 .xlsx。")
        else:
            raise ImportPackageError("只支持 .xlsx、.csv，或包含表格与图片的 .zip。")
    except Exception:
        shutil.rmtree(destination, ignore_errors=True)
        raise
    return destination


def find_source_file(staging_dir: Path) -> Path:
    candidates = []
    for path in staging_dir.rglob("*"):
        if not path.is_file():
            continue
        if any(part == "__MACOSX" for part in path.parts):
            continue
        if path.name.startswith("~$") or path.name.startswith("._"):
            continue
        if path.suffix.lower() in {".xlsx", ".csv"}:
            candidates.append(path)
    if not candidates:
        raise ImportPackageError("导入包内没有找到 .xlsx 或 .csv 文件。")
    if len(candidates) > 1:
        raise ImportPackageError("导入包内只能包含一个 .xlsx 或 .csv 文件。")
    return candidates[0]


def _decode_csv(data: bytes) -> str:
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ImportPackageError("CSV 文件编码无法识别，请另存为 UTF-8 或 GB18030 编码。")


def _iter_rows(path: Path):
    suffix = path.suffix.lower()
    if suffix == ".xlsx":
        try:
            workbook = load_workbook(filename=path, read_only=True, data_only=True)
        except Exception as exc:
            raise ImportPackageError("无法读取 Excel 文件，请确认它是有效的 .xlsx 文件。") from exc
        try:
            if not workbook.worksheets:
                raise ImportPackageError("Excel 文件中没有工作表。")
            worksheet = workbook.worksheets[0]
            for row_number, values in enumerate(worksheet.iter_rows(values_only=True), start=1):
                yield row_number, list(values)
        finally:
            workbook.close()
    elif suffix == ".csv":
        text = _decode_csv(path.read_bytes())
        reader = csv.reader(io.StringIO(text))
        for values in reader:
            yield reader.line_num, list(values)
    else:
        raise ImportPackageError("不支持的文件类型。")


def _cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _row_is_empty(cells: list) -> bool:
    return not any(_cell_text(cell) for cell in cells)


def _normalize_header(value) -> str:
    text = _cell_text(value).replace("\ufeff", "")
    return re.sub(r"\s+", "", text)


def _build_header_map(header_cells: list) -> dict[str, int]:
    header_map: dict[str, int] = {}
    for index, cell in enumerate(header_cells):
        name = _normalize_header(cell)
        if not name:
            continue
        canonical = HEADER_ALIASES.get(name, name)
        if canonical not in HEADER_SET:
            continue
        if canonical in header_map:
            raise ImportPackageError(f"表头重复：{canonical}。")
        header_map[canonical] = index
    missing = [name for name in ("题型", "题干") if name not in header_map]
    if missing:
        raise ImportPackageError("缺少必需的列：" + "、".join(missing) + "。")
    return header_map


def _next_header(rows):
    for row_number, cells in rows:
        if _row_is_empty(cells):
            continue
        return row_number, cells
    raise ImportPackageError("表格是空的，未找到表头。")


def _parse_choice_letters(raw: str) -> tuple[list[str], str | None]:
    cleaned = re.sub(r"[\s,，、;；/|]+", "", raw).upper()
    if not cleaned:
        return [], "答案不能为空。"
    if any(character not in OPTION_LABELS for character in cleaned):
        return [], "答案只能包含 A-F 中的选项字母。"
    labels: list[str] = []
    for character in cleaned:
        if character not in labels:
            labels.append(character)
    return labels, None


def _parse_true_false(raw: str) -> tuple[str, str | None]:
    value = raw.strip().casefold()
    if value in TRUE_VALUES:
        return "T", None
    if value in FALSE_VALUES:
        return "F", None
    return "", "判断题答案只能填“对”或“错”。"


def _parse_fill_blanks(raw: str) -> tuple[list[str], str | None]:
    if not raw.strip():
        return [], "填空题答案不能为空。"
    segments = raw.split("||")
    blanks = []
    for index, segment in enumerate(segments, start=1):
        alternatives = [item.strip() for item in segment.split("|") if item.strip()]
        if not alternatives:
            return [], f"第 {index} 空没有可接受答案。"
        blanks.append("|".join(alternatives))
    return blanks, None


def _parse_tags(raw: str) -> list[str]:
    tags = []
    for part in re.split(r"[,，、;；\n]+", raw):
        name = part.strip()
        if name and name not in tags:
            tags.append(name)
    return tags


def _clean_image_src(raw_src: str) -> str:
    source = raw_src.strip()
    if source.startswith("<") and source.endswith(">"):
        source = source[1:-1].strip()
    return source


def _classify_image_ref(raw_src: str, base_dir: Path) -> tuple[str, Path | None]:
    source = _clean_image_src(raw_src)
    if not source:
        return "invalid", None
    if source.startswith("//") or re.match(r"^(?:https?:|data:|mailto:)", source, re.IGNORECASE):
        return "external", None
    if source.startswith("/media/"):
        return "media", None
    if (
        source.startswith("/")
        or source.startswith("\\")
        or source.startswith("~")
        or re.match(r"^[A-Za-z]:[\\/]", source)
        or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", source)
    ):
        return "invalid", None
    decoded = unquote(source).replace("\\", "/")
    if "\x00" in decoded:
        return "invalid", None
    candidate = (base_dir / decoded).resolve()
    if not candidate.is_relative_to(base_dir.resolve()):
        return "invalid", None
    return "local", candidate


def _validate_markdown_images(
    text: str,
    *,
    field_label: str,
    base_dir: Path,
    validation_cache: dict[Path, str | None],
    row_errors: list[str],
    local_paths: set[Path],
) -> None:
    for match in IMAGE_REF_RE.finditer(text or ""):
        raw_src = match.group(2)
        kind, path = _classify_image_ref(raw_src, base_dir)
        if kind in {"external", "media"}:
            continue
        if kind == "invalid" or path is None:
            row_errors.append(f"{field_label}：图片路径无效或不安全：{raw_src}")
            continue
        local_paths.add(path)
        if path not in validation_cache:
            try:
                validate_image_path(path)
                validation_cache[path] = None
            except ImageUploadError as exc:
                validation_cache[path] = str(exc)
        problem = validation_cache[path]
        if problem:
            row_errors.append(f"{field_label}：图片 {raw_src} 无法使用：{problem}")


def _row_value(cells: list, header_map: dict[str, int], name: str) -> str:
    index = header_map.get(name)
    if index is None or index >= len(cells):
        return ""
    return _cell_text(cells[index])


def _parse_row(
    row_number: int,
    cells: list,
    header_map: dict[str, int],
    base_dir: Path,
    validation_cache: dict[Path, str | None],
    local_paths: set[Path],
) -> tuple[ParsedQuestion | None, list[str]]:
    errors: list[str] = []

    def value(name: str) -> str:
        return _row_value(cells, header_map, name)

    type_raw = value("题型")
    type_value = None
    if type_raw:
        type_value = TYPE_ALIASES.get(type_raw.casefold())
    if type_value is None:
        errors.append(f"题型“{type_raw or '空'}”无效，请填写单选题/多选题/判断题/填空题/简答题。")

    stem = value("题干")
    if not stem:
        errors.append("题干不能为空。")

    explanation = value("解析")
    category = value("分类") or "未分类"
    if len(category) > 80:
        errors.append("分类名称不能超过 80 个字符。")

    tags = _parse_tags(value("标签"))
    if len(tags) > 20:
        errors.append("标签数量不能超过 20 个。")
    if any(len(tag) > 60 for tag in tags):
        errors.append("单个标签不能超过 60 个字符。")

    _validate_markdown_images(
        stem,
        field_label="题干",
        base_dir=base_dir,
        validation_cache=validation_cache,
        row_errors=errors,
        local_paths=local_paths,
    )
    _validate_markdown_images(
        explanation,
        field_label="解析",
        base_dir=base_dir,
        validation_cache=validation_cache,
        row_errors=errors,
        local_paths=local_paths,
    )

    if type_value is None:
        return None, list(dict.fromkeys(errors))

    options: list[OptionData] = []
    reference_answer = ""
    tf_answer = ""
    blanks: list[str] = []

    if type_value in {QuestionType.SINGLE, QuestionType.MULTIPLE}:
        option_texts: dict[str, str] = {}
        for label in OPTION_LABELS:
            text = value(f"选项{label}")
            if text:
                option_texts[label] = text
        if len(option_texts) < 2:
            errors.append("选择题至少需要 2 个非空选项。")
        for label, text in option_texts.items():
            _validate_markdown_images(
                text,
                field_label=f"选项{label}",
                base_dir=base_dir,
                validation_cache=validation_cache,
                row_errors=errors,
                local_paths=local_paths,
            )

        answer_raw = value("答案")
        answer_labels, answer_error = _parse_choice_letters(answer_raw)
        if answer_error:
            errors.append(answer_error)
        else:
            missing_labels = [label for label in answer_labels if label not in option_texts]
            if missing_labels:
                errors.append("答案字母没有对应选项：" + "、".join(missing_labels) + "。")
            if len(option_texts) >= 2:
                if type_value == QuestionType.SINGLE and len(answer_labels) != 1:
                    errors.append("单选题答案必须恰好是一个选项字母。")
                if type_value == QuestionType.MULTIPLE and len(answer_labels) < 2:
                    errors.append(
                        "多选题至少需要两个正确选项；如果只有一个正确答案，请使用单选题。"
                    )
            correct_labels = set(answer_labels)
            options = [
                OptionData(
                    label=label,
                    text=text,
                    is_correct=label in correct_labels,
                )
                for label, text in option_texts.items()
            ]

    elif type_value == QuestionType.TRUE_FALSE:
        tf_answer, tf_error = _parse_true_false(value("答案"))
        if tf_error:
            errors.append(tf_error)

    elif type_value == QuestionType.FILL:
        blanks, fill_error = _parse_fill_blanks(value("答案"))
        if fill_error:
            errors.append(fill_error)

    elif type_value == QuestionType.SHORT:
        reference_answer = value("参考答案")
        if not reference_answer:
            errors.append("简答题必须在“参考答案”列填写参考答案。")
        _validate_markdown_images(
            reference_answer,
            field_label="参考答案",
            base_dir=base_dir,
            validation_cache=validation_cache,
            row_errors=errors,
            local_paths=local_paths,
        )

    errors = list(dict.fromkeys(errors))
    if errors:
        return None, errors

    return (
        ParsedQuestion(
            row=row_number,
            type=type_value,
            stem=stem,
            explanation=explanation,
            reference_answer=reference_answer,
            tf_answer=tf_answer,
            category=category,
            tags=tags,
            options=options,
            blanks=blanks,
        ),
        [],
    )


def _build_summary(
    questions: list[ParsedQuestion],
    local_paths: set[Path],
    total_rows: int,
    errors: list[dict],
) -> dict:
    counts = Counter(question.type for question in questions)
    type_rows = []
    for type_value, type_label in QuestionType.choices:
        type_rows.append(
            {
                "value": type_value,
                "label": type_label,
                "count": counts.get(type_value, 0),
            }
        )
    categories = sorted({question.category for question in questions})
    tag_names = sorted({tag for question in questions for tag in question.tags})
    sample = []
    for question in questions[:12]:
        sample.append(
            {
                "row": question.row,
                "type_label": QuestionType(question.type).label,
                "stem": plain_excerpt(question.stem, 70),
                "category": question.category,
                "tags": question.tags,
            }
        )
    return {
        "total_rows": total_rows,
        "valid_questions": len(questions),
        "error_count": len(errors),
        "by_type": type_rows,
        "categories": categories,
        "tag_count": len(tag_names),
        "image_count": len(local_paths),
        "sample": sample,
    }


def parse_import(staging_dir: Path) -> ParsedImport:
    source_path = find_source_file(Path(staging_dir))
    base_dir = source_path.parent.resolve()
    rows = _iter_rows(source_path)
    try:
        __header_row_number, header_cells = _next_header(rows)
    except StopIteration as exc:
        raise ImportPackageError("表格是空的，未找到表头。") from exc
    header_map = _build_header_map(header_cells)

    errors: list[dict] = []
    questions: list[ParsedQuestion] = []
    total_rows = 0
    validation_cache: dict[Path, str | None] = {}
    local_paths: set[Path] = set()

    for row_number, cells in rows:
        if _row_is_empty(cells):
            continue
        total_rows += 1
        if total_rows > settings.IMPORT_MAX_ROWS:
            errors.append(
                {
                    "row": row_number,
                    "message": f"题目行数超过上限 {settings.IMPORT_MAX_ROWS}，请拆分文件后导入。",
                }
            )
            break

        try:
            question, row_errors = _parse_row(
                row_number,
                cells,
                header_map,
                base_dir,
                validation_cache,
                local_paths,
            )
        except Exception:
            logger.exception("Unhandled import row error at row %s", row_number)
            row_errors = ["该行内容无法解析，请检查单元格格式。"]
            question = None

        if question is not None and not row_errors:
            questions.append(question)
            continue

        for message in row_errors:
            if len(errors) >= MAX_ERRORS:
                break
            errors.append({"row": row_number, "message": message})
        if len(errors) >= MAX_ERRORS:
            errors.append({"row": 0, "message": "错误过多，已停止解析；请先修正前面列出的问题。"})
            break

    if total_rows == 0:
        errors.append({"row": 0, "message": "表格里没有题目数据。"})
    if len(local_paths) > settings.IMPORT_MAX_IMAGES:
        errors.append(
            {
                "row": 0,
                "message": f"引用图片数量超过上限 {settings.IMPORT_MAX_IMAGES}。",
            }
        )
    if not questions and not errors:
        errors.append({"row": 0, "message": "没有找到有效的题目。"})

    summary = _build_summary(questions, local_paths, total_rows, errors)
    return ParsedImport(
        staging_dir=Path(staging_dir),
        source_path=source_path,
        questions=questions,
        errors=errors,
        total_rows=total_rows,
        summary=summary,
    )


def _resolve_markdown_images(
    text: str,
    *,
    base_dir: Path,
    image_cache: dict[Path, str],
    saved_urls: list[str],
) -> str:
    if not text:
        return text

    def replace(match: re.Match) -> str:
        raw_src = match.group(2)
        kind, path = _classify_image_ref(raw_src, base_dir)
        if kind in {"external", "media"}:
            return match.group(0)
        if kind != "local" or path is None:
            raise ImportPackageError(f"图片路径无效或不安全：{raw_src}")
        if path not in image_cache:
            try:
                url = save_local_image(path, folder="questions", max_dimension=4096)
            except ImageUploadError as exc:
                raise ImportPackageError(f"图片 {raw_src} 无法导入：{exc}") from exc
            image_cache[path] = url
            saved_urls.append(url)
        return f"{match.group(1)}{image_cache[path]}{match.group(3)}"

    return IMAGE_REF_RE.sub(replace, text)


def import_parsed(parsed: ParsedImport) -> int:
    if parsed.errors:
        raise ImportPackageError("导入包中存在错误，不能导入。")
    base_dir = parsed.base_dir
    image_cache: dict[Path, str] = {}
    saved_urls: list[str] = []

    try:
        with transaction.atomic():
            for item in parsed.questions:
                stem = _resolve_markdown_images(
                    item.stem,
                    base_dir=base_dir,
                    image_cache=image_cache,
                    saved_urls=saved_urls,
                )
                explanation = _resolve_markdown_images(
                    item.explanation,
                    base_dir=base_dir,
                    image_cache=image_cache,
                    saved_urls=saved_urls,
                )
                reference_answer = _resolve_markdown_images(
                    item.reference_answer,
                    base_dir=base_dir,
                    image_cache=image_cache,
                    saved_urls=saved_urls,
                )
                resolved_options = []
                for option in item.options:
                    resolved_options.append(
                        (
                            option.label,
                            _resolve_markdown_images(
                                option.text,
                                base_dir=base_dir,
                                image_cache=image_cache,
                                saved_urls=saved_urls,
                            ),
                            option.is_correct,
                        )
                    )

                category, _ = Category.objects.get_or_create(name=item.category)
                tag_objects = []
                for tag_name in item.tags:
                    tag, _ = Tag.objects.get_or_create(name=tag_name)
                    tag_objects.append(tag)

                question = Question.objects.create(
                    type=item.type,
                    stem=stem,
                    explanation=explanation,
                    reference_answer=reference_answer,
                    tf_answer=item.tf_answer,
                    category=category,
                    is_active=True,
                )
                if resolved_options:
                    ChoiceOption.objects.bulk_create(
                        [
                            ChoiceOption(
                                question=question,
                                label=label,
                                text=text,
                                is_correct=is_correct,
                                order=index,
                            )
                            for index, (label, text, is_correct) in enumerate(
                                resolved_options, start=1
                            )
                        ]
                    )
                if item.blanks:
                    FillBlank.objects.bulk_create(
                        [
                            FillBlank(question=question, order=index, answers=answers)
                            for index, answers in enumerate(item.blanks, start=1)
                        ]
                    )
                if tag_objects:
                    question.tags.set(tag_objects)
    except Exception:
        for url in saved_urls:
            delete_media_url(url)
        raise

    return len(parsed.questions)


def build_template_xlsx() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "题目"
    header_fill = PatternFill("solid", fgColor="0F4C43")
    header_font = Font(bold=True, color="FFFFFF")
    header_alignment = Alignment(horizontal="center", vertical="center")

    sheet.append(HEADER_NAMES)
    for cell in sheet[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = header_alignment
    widths = [10, 60, 30, 30, 30, 30, 30, 30, 18, 40, 40, 16, 24]
    for column, width in zip("ABCDEFGHIJKLM", widths, strict=True):
        sheet.column_dimensions[column].width = width
    for row in sheet.iter_rows(min_row=2, max_row=5001, min_col=1, max_col=len(HEADER_NAMES)):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    sheet.freeze_panes = "A2"
    validation = DataValidation(
        type="list",
        formula1='"单选题,多选题,判断题,填空题,简答题"',
        allow_blank=False,
    )
    validation.error = "请选择单选题、多选题、判断题、填空题或简答题。"
    validation.errorTitle = "题型无效"
    sheet.add_data_validation(validation)
    validation.add("A2:A5001")

    example = workbook.create_sheet("示例")
    example.append(HEADER_NAMES)
    for cell in example[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = header_alignment
    example.append(
        ["单选题", "下列哪个是示例题干？", "选项一", "选项二", "选项三", "选项四", "", "", "A", "", "这是解析。", "示例", "示例,单选"]
    )
    example.append(
        ["多选题", "多选题示例：选出所有正确项。", "甲", "乙", "丙", "丁", "", "", "AB", "", "", "示例", "示例,多选"]
    )
    example.append(["判断题", "判断题示例：地球是圆的。", "", "", "", "", "", "", "对", "", "", "示例", "示例,判断"])
    example.append(["填空题", "填空题示例：____ 和 ____。", "", "", "", "", "", "", "北京||上海", "", "", "示例", "示例,填空"])
    example.append(
        ["简答题", "简答题示例：请简述你的理解。", "", "", "", "", "", "", "", "参考答案要点……", "", "示例", "示例,简答"]
    )
    for row in example.iter_rows(min_row=2, max_row=example.max_row, min_col=1, max_col=len(HEADER_NAMES)):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    for column, width in zip("ABCDEFGHIJKLM", widths, strict=True):
        example.column_dimensions[column].width = width

    instructions = workbook.create_sheet("填写说明")
    instructions.append(["项目", "说明"])
    for cell in instructions[1]:
        cell.fill = header_fill
        cell.font = header_font
    instruction_rows = [
        ("读取范围", "只读取第一张工作表（本模板为“题目”）的第一个非空行作为表头，之后每行一题。"),
        ("题型", "单选题 / 多选题 / 判断题 / 填空题 / 简答题。"),
        ("选择题", "至少填写两个选项；答案填写正确选项字母，如 A 或 ABD。多选题至少两个正确字母。"),
        ("判断题", "答案填写“对”或“错”。"),
        ("填空题", "多个空用 || 分隔；同一个空有多个可接受答案时用 | 分隔，例如：北京||上海，或 北京|Beijing||上海。"),
        ("简答题", "参考答案填写在“参考答案”列；按参考答案自评对错。"),
        ("图片", "任意文本列都可以用 ![说明](images/文件名.png) 引用图片；把图片放在与表格同目录的 images 文件夹，再整体打包成 .zip 上传。"),
        ("图片（续）", "支持 JPG、PNG、WebP、HEIC；单张不超过 10MB。外部 http(s) 图片不会下载。"),
        ("分类", "每题一个分类；留空时归入“未分类”。"),
        ("标签", "多个标签用逗号、顿号或分号分隔。"),
        ("上传方式", "没有图片可以直接上传 .xlsx 或 .csv；有图片必须上传包含表格和图片文件夹的 .zip。"),
        ("限制", "单次最多 5000 题；导入前会全量校验；任何一行有错误都不会写入题目数据。"),
        ("换行", "单元格内可以换行；保存为 CSV 时请使用 UTF-8 编码。"),
    ]
    for row in instruction_rows:
        instructions.append(list(row))
    instructions.column_dimensions["A"].width = 16
    instructions.column_dimensions["B"].width = 100
    for row in instructions.iter_rows(min_row=2, max_row=instructions.max_row):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)

    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def build_template_csv() -> bytes:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(HEADER_NAMES)
    return output.getvalue().encode("utf-8-sig")
