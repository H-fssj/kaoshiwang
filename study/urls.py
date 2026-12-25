from django.urls import path

from study.views import auth, dashboard, exams, imports, library, media, practice, settings_views

urlpatterns = [
    path("", dashboard.home, name="home"),
    path("login/", auth.login_view, name="login"),
    path("logout/", auth.logout_view, name="logout"),
    path("practice/", practice.setup, name="practice_setup"),
    path("practice/<int:session_id>/", practice.run, name="practice_run"),
    path(
        "practice/<int:session_id>/answer/",
        practice.submit_answer,
        name="practice_answer",
    ),
    path(
        "practice/<int:session_id>/assess/",
        practice.self_assess,
        name="practice_self_assess",
    ),
    path(
        "practice/<int:session_id>/next/",
        practice.next_question,
        name="practice_next",
    ),
    path("practice/<int:session_id>/skip/", practice.skip_question, name="practice_skip"),
    path("practice/<int:session_id>/summary/", practice.summary, name="practice_summary"),
    path("wrongbook/", library.wrongbook, name="wrongbook"),
    path("wrongbook/<int:entry_id>/remove/", library.wrongbook_remove, name="wrongbook_remove"),
    path("favorites/", library.favorites, name="favorites"),
    path("stats/", library.stats, name="stats"),
    path("exams/", exams.exam_list, name="exam_list"),
    path("exams/<int:paper_id>/start/", exams.start_exam, name="exam_start"),
    path("exams/session/<int:session_id>/", exams.exam_session, name="exam_session"),
    path(
        "exams/session/<int:session_id>/question/<int:order>/",
        exams.exam_question,
        name="exam_question",
    ),
    path(
        "exams/session/<int:session_id>/question/<int:order>/answer/",
        exams.exam_answer,
        name="exam_answer",
    ),
    path(
        "exams/session/<int:session_id>/result/",
        exams.exam_result,
        name="exam_result",
    ),
    path(
        "exams/session/<int:session_id>/item/<int:item_id>/assess/",
        exams.assess_item,
        name="exam_item_assess",
    ),
    path("import/", imports.upload, name="import_upload"),
    path("import/template/", imports.template_download, name="import_template"),
    path("import/<uuid:batch_id>/", imports.preview, name="import_preview"),
    path("import/<uuid:batch_id>/confirm/", imports.confirm, name="import_confirm"),
    path("import/<uuid:batch_id>/cancel/", imports.cancel, name="import_cancel"),
    path("settings/", settings_views.settings_page, name="settings"),
    path("settings/backup/", settings_views.backup_download, name="backup_download"),
    path(
        "settings/backups/<str:name>/",
        settings_views.backup_file_download,
        name="backup_file",
    ),
    path(
        "questions/<int:question_id>/favorite/",
        practice.toggle_favorite_view,
        name="toggle_favorite",
    ),
    path("manage/upload-image/", media.upload_image, name="admin_upload_image"),
    path("healthz/", media.healthz, name="healthz"),
    path("robots.txt", media.robots_txt, name="robots"),
    path("media/<path:path>", media.serve_media, name="serve_media"),
]
