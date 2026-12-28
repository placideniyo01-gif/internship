import re


class GlobalBackButtonMiddleware:
    EXCLUDED_PATHS = {
        "/",
        "/dashboard/",
        "/dashboard/welcome/",
    }

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        if (
            request.path in self.EXCLUDED_PATHS
            or response.status_code != 200
            or response.streaming
            or not response.get("Content-Type", "").lower().startswith("text/html")
        ):
            return response

        try:
            html = response.content.decode(response.charset or "utf-8")

            if 'id="global-browser-back-button"' not in html:
                button = """
<div id="global-back-button-container">
    <button
        id="global-browser-back-button"
        type="button"
        aria-label="Go back"
        title="Go back"
        onclick="if (window.history.length > 1) { window.history.back(); } else { window.location.href = '/dashboard/'; }"
    >&#8592;</button>
</div>

<style id="global-back-button-style">
#global-back-button-container {
    display: block;
    width: 100%;
    position: relative;
    margin: 10px 0 12px 0;
    padding-left: 14px;
    box-sizing: border-box;
    z-index: 1000;
}
#global-browser-back-button {
    width: 42px;
    height: 42px;
    display: flex;
    align-items: center;
    justify-content: center;
    border: 1px solid rgba(255,255,255,0.25);
    border-radius: 50%;
    background: #051230;
    color: #ffffff;
    font-size: 27px;
    line-height: 1;
    cursor: pointer;
    transition: background 0.2s, transform 0.2s;
}
#global-browser-back-button:hover {
    background: #173d78;
    transform: translateX(-2px);
}
</style>
"""

                body_match = re.search(r"<body\b[^>]*>", html, re.IGNORECASE)

                if body_match:
                    position = body_match.end()
                    html = html[:position] + button + html[position:]
                    response.content = html.encode(response.charset or "utf-8")
                    response.headers.pop("Content-Length", None)

        except (UnicodeDecodeError, LookupError):
            pass

        return response
