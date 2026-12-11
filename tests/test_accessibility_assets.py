"""
Regression tests for Phase 3 static asset cache busting and WCAG contrast fixes.
"""

import re

from app import templating


def _relative_luminance(hex_color: str) -> float:
    r, g, b = (int(hex_color[i : i + 2], 16) / 255.0 for i in (1, 3, 5))

    def linearize(channel: float) -> float:
        return channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4

    return 0.2126 * linearize(r) + 0.7152 * linearize(g) + 0.0722 * linearize(b)


def _contrast_ratio(fg: str, bg: str) -> float:
    l1, l2 = sorted((_relative_luminance(fg), _relative_luminance(bg)), reverse=True)
    return (l1 + 0.05) / (l2 + 0.05)


class TestStaticAssetCacheBusting:
    """Verify automatic versioned URLs for CSS, JS, and favicon assets."""

    def test_rendered_pages_include_versioned_css_and_js(self, client):
        for route in ["/", "/code-lab", "/practical-studio", "/my-practicals", "/viva-arena"]:
            resp = client.get(route)
            assert resp.status_code == 200

            css_match = re.search(r'href="(/static/css/style\.css\?v=[0-9a-f]{10})"', resp.text)
            js_match = re.search(r'src="(/static/js/app\.js\?v=[0-9a-f]{10})"', resp.text)
            icon_match = re.search(r'href="(/static/favicon\.svg\?v=[0-9a-f]{10})"', resp.text)

            assert css_match is not None, f"Missing versioned style.css on {route}"
            assert js_match is not None, f"Missing versioned app.js on {route}"
            assert icon_match is not None, f"Missing versioned favicon.svg on {route}"

            assert client.get(css_match.group(1)).status_code == 200
            assert client.get(js_match.group(1)).status_code == 200
            assert client.get(icon_match.group(1)).status_code == 200

    def test_static_url_updates_when_file_changes_and_stays_stable_otherwise(self, tmp_path, monkeypatch):
        sample = tmp_path / "js" / "sample.js"
        sample.parent.mkdir(parents=True)
        sample.write_text("console.log('v1');", encoding="utf-8")

        monkeypatch.setattr(templating, "STATIC_DIR", tmp_path)
        templating._hash_static_file.cache_clear()

        url1 = templating.static_url("js/sample.js")
        url2 = templating.static_url("js/sample.js")
        assert url1 == url2
        assert re.fullmatch(r"/static/js/sample\.js\?v=[0-9a-f]{10}", url1)

        sample.write_text("console.log('v2-updated');", encoding="utf-8")
        url3 = templating.static_url("js/sample.js")
        assert url3 != url1
        assert re.fullmatch(r"/static/js/sample\.js\?v=[0-9a-f]{10}", url3)

    def test_static_url_handles_missing_and_traversal_paths_safely(self):
        assert templating.static_url("missing/file.js") == "/static/missing/file.js"
        assert templating.static_url("../../.env") == "/static/../../.env"


class TestContrastAccessibility:
    """Verify muted text tokens and IDE surfaces meet WCAG AA 4.5:1 contrast."""

    def test_muted_text_color_meets_wcag_aa_on_all_dark_surfaces(self, client):
        css = client.get("/static/css/style.css").text
        match = re.search(r"--text-muted:\s*(#[0-9a-fA-F]{6})\s*;", css)
        assert match is not None
        muted_hex = match.group(1)
        assert muted_hex.lower() != "#666666"

        dark_surfaces = {
            "bg-main": "#050505",
            "bg-sidebar": "#090909",
            "bg-card": "#151515",
            "bg-card-secondary": "#1C1C1C",
            "bg-input": "#111111",
            "bg-hover": "#1e1e1e",
            "ide-gutter-footer": "#07080c",
        }
        for name, bg_hex in dark_surfaces.items():
            ratio = _contrast_ratio(muted_hex, bg_hex)
            assert ratio >= 4.5, f"{muted_hex} on {name} ({bg_hex}) has contrast {ratio:.2f} < 4.5"

        assert "color: #4b5563;" not in css
        assert "color: #6b7280;" not in css
