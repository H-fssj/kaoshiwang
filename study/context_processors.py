from django.conf import settings

_NAV_SECTIONS = {
    "home": "home",
    "practice_setup": "practice",
    "practice_run": "practice",
    "practice_summary": "practice",
    "wrongbook": "wrongbook",
    "favorites": "favorites",
    "stats": "stats",
    "exam_list": "exams",
    "exam_session": "exams",
    "exam_question": "exams",
    "exam_result": "exams",
    "import_upload": "imports",
    "import_preview": "imports",
    "settings": "settings",
}


def app_meta(request):
    match = getattr(request, "resolver_match", None)
    url_name = match.url_name if match else ""
    return {
        "APP_NAME": settings.APP_NAME,
        "APP_VERSION": settings.APP_VERSION,
        "nav_section": _NAV_SECTIONS.get(url_name, ""),
        "MAX_ANSWER_IMAGES": settings.MAX_ANSWER_IMAGES,
    }
