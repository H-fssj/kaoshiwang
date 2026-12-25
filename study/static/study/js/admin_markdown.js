(function () {
    "use strict";

    function getCookie(name) {
        var cookies = document.cookie ? document.cookie.split(";") : [];
        for (var i = 0; i < cookies.length; i++) {
            var cookie = cookies[i].trim();
            if (cookie.substring(0, name.length + 1) === name + "=") {
                return decodeURIComponent(cookie.substring(name.length + 1));
            }
        }
        return "";
    }

    function insertAtCursor(textarea, text) {
        var start = textarea.selectionStart;
        var end = textarea.selectionEnd;
        textarea.value = textarea.value.substring(0, start) + text + textarea.value.substring(end);
        textarea.selectionStart = textarea.selectionEnd = start + text.length;
        textarea.focus();
        textarea.dispatchEvent(new Event("input", { bubbles: true }));
    }

    function initEditor(textarea) {
        if (textarea.dataset.markdownReady === "1") {
            return;
        }
        textarea.dataset.markdownReady = "1";

        var toolbar = document.createElement("div");
        toolbar.className = "admin-markdown-toolbar";

        var button = document.createElement("button");
        button.type = "button";
        button.className = "admin-markdown-upload-btn";
        button.textContent = "插入图片";
        button.title = "上传一张图片并插入 Markdown";

        var fileInput = document.createElement("input");
        fileInput.type = "file";
        fileInput.accept = "image/*,.heic,.heif";
        fileInput.hidden = true;

        toolbar.appendChild(button);
        toolbar.appendChild(fileInput);
        textarea.parentNode.insertBefore(toolbar, textarea);

        button.addEventListener("click", function () {
            fileInput.click();
        });

        fileInput.addEventListener("change", function () {
            var file = fileInput.files && fileInput.files[0];
            if (!file) {
                return;
            }
            var originalLabel = button.textContent;
            button.disabled = true;
            button.textContent = "上传中…";
            var formData = new FormData();
            formData.append("image", file);

            fetch("/manage/upload-image/", {
                method: "POST",
                credentials: "same-origin",
                headers: { "X-CSRFToken": getCookie("csrftoken") },
                body: formData,
            })
                .then(function (response) {
                    return response.json().then(function (data) {
                        return { ok: response.ok, status: response.status, data: data };
                    });
                })
                .then(function (result) {
                    if (!result.ok) {
                        throw new Error(result.data.error || "图片上传失败。");
                    }
                    insertAtCursor(textarea, result.data.markdown || "");
                })
                .catch(function (error) {
                    window.alert(error.message || "图片上传失败，请稍后重试。");
                })
                .finally(function () {
                    button.disabled = false;
                    button.textContent = originalLabel;
                    fileInput.value = "";
                });
        });
    }

    function initEditors(root) {
        (root || document)
            .querySelectorAll("textarea.admin-markdown")
            .forEach(function (textarea) {
                initEditor(textarea);
            });
    }

    function ready() {
        initEditors(document);
        if (window.django && window.django.jQuery) {
            window.django.jQuery(document).on("formset:added", function (event) {
                initEditors(event.target);
            });
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", ready);
    } else {
        ready();
    }
})();
