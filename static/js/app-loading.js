(function () {
    "use strict";

    const overlay = document.getElementById("appLoadingOverlay");

    if (!overlay) return;

    function hideLoader() {
        document.documentElement.classList.remove("app-loading-active");
    }

    function showLoader() {
        document.documentElement.classList.add("app-loading-active");
    }

    window.addEventListener("load", hideLoader);
    window.addEventListener("pageshow", hideLoader);

    document.addEventListener("click", function (event) {
        const link = event.target.closest("a");

        if (!link) return;
        if (event.defaultPrevented) return;
        if (event.button !== 0) return;
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        if (link.target && link.target !== "_self") return;
        if (link.hasAttribute("download")) return;

        const href = link.getAttribute("href");

        if (!href || href.startsWith("#") ||
            href.startsWith("javascript:") ||
            href.startsWith("mailto:") ||
            href.startsWith("tel:")) return;

        const destination = new URL(href, window.location.href);

        if (destination.origin !== window.location.origin) return;
        if (destination.href === window.location.href) return;

        showLoader();
    });

    document.addEventListener("submit", function (event) {
        const form = event.target;

        if (!(form instanceof HTMLFormElement)) return;
        if (event.defaultPrevented) return;

        if (!form.checkValidity()) return;

        const target = form.getAttribute("target");

        if (target && target !== "_self") return;

        showLoader();
    }, true);

})();