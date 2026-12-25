(function () {
    "use strict";

    function setupSidebar() {
        var body = document.body;
        var toggles = document.querySelectorAll(".js-menu-toggle");
        var closes = document.querySelectorAll(".js-menu-close");
        var overlay = document.querySelector(".nav-overlay");

        function setOpen(open) {
            body.classList.toggle("nav-open", open);
            toggles.forEach(function (toggle) {
                toggle.setAttribute("aria-expanded", open ? "true" : "false");
            });
        }

        toggles.forEach(function (toggle) {
            toggle.addEventListener("click", function () {
                setOpen(!body.classList.contains("nav-open"));
            });
        });
        closes.forEach(function (close) {
            close.addEventListener("click", function () {
                setOpen(false);
            });
        });
        if (overlay) {
            overlay.addEventListener("click", function () {
                setOpen(false);
            });
        }
        document.addEventListener("keydown", function (event) {
            if (event.key === "Escape") {
                setOpen(false);
            }
        });
        document.querySelectorAll(".side-link").forEach(function (link) {
            link.addEventListener("click", function () {
                if (window.matchMedia("(max-width: 991.98px)").matches) {
                    setOpen(false);
                }
            });
        });
    }

    function setupPasswordToggles() {
        document.querySelectorAll("[data-toggle-password]").forEach(function (button) {
            button.addEventListener("click", function () {
                var targetId = button.getAttribute("data-toggle-password");
                var input = document.getElementById(targetId);
                if (!input) {
                    return;
                }
                var showing = input.type === "text";
                input.type = showing ? "password" : "text";
                button.setAttribute("aria-pressed", showing ? "false" : "true");
                button.setAttribute("aria-label", showing ? "显示密码" : "隐藏密码");
                var icon = button.querySelector("i");
                if (icon) {
                    icon.classList.toggle("bi-eye", showing);
                    icon.classList.toggle("bi-eye-slash", !showing);
                }
                input.focus();
            });
        });
    }

    function setupImagePreviews() {
        document.querySelectorAll("input.image-input").forEach(function (input) {
            var field = input.closest(".image-upload-field");
            var preview = field ? field.querySelector(".image-preview") : null;
            if (!preview) {
                return;
            }
            var objectUrls = [];
            var state = Array.from(input.files || []);

            function clearPreview() {
                preview.innerHTML = "";
                objectUrls.forEach(function (url) {
                    URL.revokeObjectURL(url);
                });
                objectUrls = [];
            }

            function setFiles(files) {
                state = files;
                try {
                    var transfer = new DataTransfer();
                    files.forEach(function (file) {
                        transfer.items.add(file);
                    });
                    input.files = transfer.files;
                } catch (error) {
                    // The preview still works when the browser cannot replace
                    // the input's FileList.
                }
                render();
            }

            function render() {
                clearPreview();
                state.forEach(function (file, index) {
                    var url = URL.createObjectURL(file);
                    objectUrls.push(url);
                    var item = document.createElement("div");
                    item.className = "preview-item";
                    var image = document.createElement("img");
                    image.src = url;
                    image.alt = file.name || "待上传图片";
                    var remove = document.createElement("button");
                    remove.type = "button";
                    remove.setAttribute("aria-label", "移除这张图片");
                    remove.textContent = "×";
                    remove.addEventListener("click", function () {
                        var nextFiles = state.slice();
                        nextFiles.splice(index, 1);
                        setFiles(nextFiles);
                    });
                    item.appendChild(image);
                    item.appendChild(remove);
                    preview.appendChild(item);
                });
            }

            input.addEventListener("change", function () {
                state = Array.from(input.files || []);
                render();
            });

            render();
        });
    }

    function setupConfirmations() {
        document.addEventListener("click", function (event) {
            var target = event.target.closest("[data-confirm]");
            if (!target) {
                return;
            }
            var message = target.getAttribute("data-confirm");
            if (message && !window.confirm(message)) {
                event.preventDefault();
                event.stopPropagation();
            }
        });
    }

    function init() {
        setupSidebar();
        setupPasswordToggles();
        setupImagePreviews();
        setupConfirmations();
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
