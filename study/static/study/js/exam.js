(function () {
    "use strict";

    function formatTime(totalSeconds) {
        var seconds = Math.max(0, totalSeconds);
        var hours = Math.floor(seconds / 3600);
        var minutes = Math.floor((seconds % 3600) / 60);
        var secs = seconds % 60;
        function two(value) {
            return value < 10 ? "0" + value : String(value);
        }
        if (hours > 0) {
            return two(hours) + ":" + two(minutes) + ":" + two(secs);
        }
        return two(minutes) + ":" + two(secs);
    }

    function initExamTimer() {
        var form = document.getElementById("exam-form");
        var timer = document.getElementById("exam-timer");
        if (!form || !timer) {
            return;
        }
        var seconds = parseInt(form.getAttribute("data-remaining-seconds") || "0", 10);
        if (Number.isNaN(seconds)) {
            seconds = 0;
        }
        var submitted = false;

        function submitOnTimeout() {
            if (submitted) {
                return;
            }
            submitted = true;
            var hidden = document.createElement("input");
            hidden.type = "hidden";
            hidden.name = "act";
            hidden.value = "timeout_submit";
            form.appendChild(hidden);
            timer.textContent = "00:00";
            timer.classList.add("is-warning");
            form.submit();
        }

        function tick() {
            timer.textContent = formatTime(seconds);
            if (seconds <= 60) {
                timer.classList.add("is-warning");
            }
            if (seconds <= 0) {
                submitOnTimeout();
                return;
            }
            seconds -= 1;
        }

        tick();
        var interval = window.setInterval(function () {
            tick();
            if (submitted) {
                window.clearInterval(interval);
            }
        }, 1000);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initExamTimer);
    } else {
        initExamTimer();
    }
})();
