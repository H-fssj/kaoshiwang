from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import transaction

from study.models import (
    Category,
    ChoiceOption,
    FillBlank,
    Paper,
    PaperItem,
    Question,
    QuestionType,
    Tag,
)


class Command(BaseCommand):
    help = "写入一小组示例题目和一套示例试卷，便于第一次打开网站时体验功能。"

    @transaction.atomic
    def handle(self, *args, **options):
        computer, _ = Category.objects.get_or_create(name="示例题库 / 计算机基础")
        geography, _ = Category.objects.get_or_create(name="示例题库 / 地理")
        if Question.objects.filter(category__in=[computer, geography]).exists():
            self.stdout.write("示例题库已经存在，跳过本次写入。")
            return

        tag_python, _ = Tag.objects.get_or_create(name="Python")
        tag_http, _ = Tag.objects.get_or_create(name="HTTP")
        tag_demo, _ = Tag.objects.get_or_create(name="示例")

        def create_question(
            *,
            category,
            qtype,
            stem,
            explanation,
            tags,
            options=None,
            tf_answer="",
            blanks=None,
            reference_answer="",
        ):
            question = Question.objects.create(
                type=qtype,
                stem=stem,
                explanation=explanation,
                tf_answer=tf_answer,
                reference_answer=reference_answer,
                category=category,
                is_active=True,
            )
            question.tags.set(tags)
            if options:
                ChoiceOption.objects.bulk_create(
                    [
                        ChoiceOption(
                            question=question,
                            label=label,
                            text=text,
                            is_correct=is_correct,
                            order=index,
                        )
                        for index, (label, text, is_correct) in enumerate(options, start=1)
                    ]
                )
            if blanks:
                FillBlank.objects.bulk_create(
                    [
                        FillBlank(question=question, order=index, answers=answers)
                        for index, answers in enumerate(blanks, start=1)
                    ]
                )
            return question

        single = create_question(
            category=computer,
            qtype=QuestionType.SINGLE,
            stem="Python 中用于定义函数的关键字是？",
            explanation="`def` 用于定义函数。",
            tags=[tag_python, tag_demo],
            options=[
                ("A", "def", True),
                ("B", "class", False),
                ("C", "return", False),
                ("D", "import", False),
            ],
        )
        multiple = create_question(
            category=computer,
            qtype=QuestionType.MULTIPLE,
            stem="以下哪些是 Python 中的可变容器类型？",
            explanation="列表、字典和集合都是可变容器；元组不可变。",
            tags=[tag_python, tag_demo],
            options=[
                ("A", "列表 list", True),
                ("B", "字典 dict", True),
                ("C", "元组 tuple", False),
                ("D", "集合 set", True),
            ],
        )
        true_false = create_question(
            category=computer,
            qtype=QuestionType.TRUE_FALSE,
            stem="Python 中 `is` 和 `==` 完全等价。",
            explanation="`is` 比较对象身份，`==` 比较值。",
            tf_answer="F",
            tags=[tag_python, tag_demo],
        )
        fill = create_question(
            category=computer,
            qtype=QuestionType.FILL,
            stem="HTTP 状态码 404 表示____，500 表示____。",
            explanation="404 是资源未找到，500 是服务器内部错误。",
            tags=[tag_http, tag_demo],
            blanks=["未找到|Not Found", "服务器内部错误|Internal Server Error"],
        )
        short = create_question(
            category=computer,
            qtype=QuestionType.SHORT,
            stem="请简述 Python 列表和元组的主要区别。",
            reference_answer="列表是可变序列，可以增删改元素；元组是不可变序列，创建后不能修改。",
            explanation="可以从可变性、是否支持修改、常见使用场景三个角度回答。",
            tags=[tag_python, tag_demo],
        )
        create_question(
            category=geography,
            qtype=QuestionType.SINGLE,
            stem="中国面积最大的省级行政区是？",
            explanation="新疆维吾尔自治区面积约 166 万平方千米。",
            tags=[tag_demo],
            options=[
                ("A", "新疆", True),
                ("B", "西藏", False),
                ("C", "内蒙古", False),
                ("D", "青海", False),
            ],
        )
        create_question(
            category=geography,
            qtype=QuestionType.TRUE_FALSE,
            stem="长江是中国最长的河流。",
            explanation="长江是中国第一长河，也是世界第三长河。",
            tf_answer="T",
            tags=[tag_demo],
        )

        paper = Paper.objects.create(
            title="示例模拟卷",
            description="由示例题库中的 5 道题组成，可以体验限时考试、自动判分和简答题自评。",
            duration_minutes=20,
        )
        for index, (question, points) in enumerate(
            [(single, 2), (multiple, 2), (true_false, 1), (fill, 2), (short, 5)],
            start=1,
        ):
            PaperItem.objects.create(
                paper=paper,
                question=question,
                order=index,
                points=points,
            )
        self.stdout.write(self.style.SUCCESS("已写入 7 道示例题目和 1 套示例试卷。"))
        self.stdout.write("可以在“开始练习”或“模拟考试”中体验。")
        self.stdout.write("示例分类以“示例题库 / ”开头，不需要时可在管理后台停用题目或删除分类。")
