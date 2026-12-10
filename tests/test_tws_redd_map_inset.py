"""Browser tests for the southwest Washington locator inset on the TWS redd webmap.

Needs Playwright for Python plus Microsoft Edge or Google Chrome, and network access to
unpkg.com (the page loads Leaflet from there). Basemap tiles are stubbed so the tests stay fast.

    python -m unittest tests.test_tws_redd_map_inset -v
"""
import base64
import re
import unittest
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

PAGE = Path(__file__).resolve().parents[1] / "docs" / "tws-redd-map" / "index.html"
PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)
TILES = re.compile(r"https://(server\.arcgisonline\.com|[abc]\.tile\.openstreetmap\.org)/.*")
EPS = 1e-9

BOUNDS_JS = """() => {
  const t = window._tws, m = t.map.getBounds(), b = t.inset.box.getBounds();
  const a = (x) => [x.getSouth(), x.getWest(), x.getNorth(), x.getEast()];
  return { main: a(m), box: a(b) };
}"""
INSET_VIEW_JS = "() => { const i = window._tws.inset.map; return [i.getCenter().lat, i.getCenter().lng, i.getZoom()]; }"
DATA_EXTENT_JS = """() => {
  const D = JSON.parse(document.getElementById('data').textContent), pts = [];
  D.redds.forEach((r) => pts.push([r[6], r[7]]));
  Object.values(D.reaches).forEach((r) => (r.g || []).forEach((p) => p.forEach((c) => pts.push([c[1], c[0]]))));
  (D.layers || []).forEach((l) => l.feats.forEach((f) => f.g.forEach((p) => p.forEach((c) => pts.push([c[1], c[0]])))));
  const ext = L.latLngBounds(pts);
  return { n: pts.length, ext: [ext.getSouth(), ext.getWest(), ext.getNorth(), ext.getEast()], contained: window._tws.inset.bounds.contains(ext) };
}"""
RECTS_JS = """() => {
  const r = (s) => { const e = document.querySelector(s); if (!e) return null; const b = e.getBoundingClientRect(); return b.width && b.height ? [b.left, b.top, b.right, b.bottom] : null; };
  return { inset: r('#inset'), wrap: r('#mapwrap'), detail: r('#detail'), scale: r('.leaflet-control-scale'),
           zoom: r('.leaflet-control-zoom'), layers: r('.leaflet-control-layers'), attr: r('#map .leaflet-control-attribution') };
}"""
SELECT_JS = """() => {
  const D = JSON.parse(document.getElementById('data').textContent), r = D.redds[0];
  window._tws.select(r[0], r[3], r[1], { noZoom: true });
}"""
FRAME_SHOWN_JS = "() => window._tws.inset.map.getBounds().pad(0.02).contains(window._tws.inset.bounds)"  # Leaflet rounds the view origin to whole pixels
HAS_DOT_JS = "() => window._tws.inset.map.hasLayer(window._tws.inset.dot)"


def act(page, js):
    """Run statements in the page (a bare expression would try to serialize the returned Leaflet map)."""
    page.evaluate("() => { " + js + "; }")


def overlaps(a, b):
    return bool(a and b and a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3])


@unittest.skipIf(sync_playwright is None, "playwright is not installed")
class InsetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = None
        for kwargs in ({"channel": "msedge"}, {"channel": "chrome"}, {}):
            try:
                cls.browser = cls.pw.chromium.launch(**kwargs)
                break
            except Exception:
                continue
        if cls.browser is None:
            cls.pw.stop()
            raise unittest.SkipTest("no Chromium-based browser available")

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open_page(self, width=1280, height=800):
        ctx = self.browser.new_context(viewport={"width": width, "height": height})
        self.addCleanup(ctx.close)
        ctx.route(TILES, lambda route: route.fulfill(status=200, content_type="image/png", body=PNG_1PX))
        page = ctx.new_page()
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(PAGE.as_uri(), wait_until="load")
        if page.evaluate("typeof L") == "undefined":
            self.skipTest("Leaflet could not be loaded from unpkg.com (offline?)")
        page.wait_for_function("window._tws && window._tws.inset")
        page.wait_for_timeout(600)  # let the initial fit-to-data animation finish
        return page

    def assert_box_matches_main(self, page, msg=""):
        b = page.evaluate(BOUNDS_JS)
        for m, x in zip(b["main"], b["box"]):
            self.assertAlmostEqual(m, x, delta=EPS, msg=f"{msg}: main={b['main']} box={b['box']}")

    def test_inset_is_a_fixed_non_interactive_sw_washington_frame(self):
        page = self.open_page()
        self.assertTrue(page.is_visible("#inset"))
        self.assertEqual(page.inner_text("#insetTitle"), "SW Washington")
        handlers = page.evaluate("""() => { const m = window._tws.inset.map;
          return [m.dragging.enabled(), m.scrollWheelZoom.enabled(), m.doubleClickZoom.enabled(), m.touchZoom.enabled(), m.boxZoom.enabled(), m.keyboard.enabled()]; }""")
        self.assertEqual(handlers, [False] * 6)
        data = page.evaluate(DATA_EXTENT_JS)
        self.assertGreater(data["n"], 1000)
        self.assertTrue(data["contained"], f"data extent {data['ext']} falls outside the SW Washington frame")
        self.assertTrue(page.evaluate(FRAME_SHOWN_JS))
        self.assertEqual(self.errors, [])

    def test_box_matches_main_extent_at_load_and_follows_pan_and_zoom(self):
        page = self.open_page()
        self.assert_box_matches_main(page, "initial")
        before = page.evaluate(INSET_VIEW_JS)
        for view in ([46.0, -123.0, 11], [45.8, -122.6, 14], [46.4, -122.2, 8], [46.3, -122.8, 5]):
            page.evaluate("(v) => { window._tws.map.setView([v[0], v[1]], v[2], { animate: false }); }", view)
            self.assert_box_matches_main(page, f"setView {view}")
        act(page, "window._tws.map.setView([46.0, -123.0], 11, { animate: false })")
        act(page, "window._tws.map.panBy([300, -120], { animate: false })")
        self.assert_box_matches_main(page, "panBy")
        act(page, "window._tws.map.fitBounds([[45.9, -122.9], [46.1, -122.5]], { animate: false })")
        self.assert_box_matches_main(page, "fitBounds")
        self.assertEqual(page.evaluate(INSET_VIEW_JS), before, "inset view must not move with the main map")
        self.assertEqual(self.errors, [])

    def test_box_stays_in_sync_through_animated_zoom_and_wheel(self):
        page = self.open_page()
        act(page, "window._tws.map.setView([46.0, -123.0], 9, { animate: false })")
        page.mouse.move(700, 400)
        page.mouse.wheel(0, -600)
        page.wait_for_timeout(1200)
        self.assert_box_matches_main(page, "after wheel zoom")
        act(page, "window._tws.map.flyTo([45.9, -122.4], 12, { duration: 0.4 })")
        page.wait_for_timeout(1000)
        self.assert_box_matches_main(page, "after flyTo")

    def test_dot_replaces_box_when_extent_is_tiny_and_note_when_outside_frame(self):
        page = self.open_page()
        act(page, "window._tws.map.setView([46.0, -123.0], 9, { animate: false })")
        self.assertFalse(page.evaluate(HAS_DOT_JS))
        act(page, "window._tws.map.setView([46.0, -123.0], 18, { animate: false })")
        self.assertTrue(page.evaluate(HAS_DOT_JS))
        center = page.evaluate("() => { const c = window._tws.inset.dot.getLatLng(); return [c.lat, c.lng]; }")
        self.assertAlmostEqual(center[0], 46.0, delta=1e-6)
        self.assertAlmostEqual(center[1], -123.0, delta=1e-6)
        act(page, "window._tws.map.setView([46.0, -123.0], 9, { animate: false })")
        self.assertFalse(page.evaluate(HAS_DOT_JS))
        act(page, "window._tws.map.setView([47.6, -117.4], 9, { animate: false })")  # Spokane
        self.assertEqual(page.inner_text("#insetTitle"), "Main map is outside this view")
        act(page, "window._tws.map.setView([46.0, -123.0], 9, { animate: false })")
        self.assertEqual(page.inner_text("#insetTitle"), "SW Washington")
        self.assertEqual(self.errors, [])

    def test_collapse_and_expand_resyncs(self):
        page = self.open_page()
        page.click("#insetToggle")
        self.assertFalse(page.is_visible("#insetMap"))
        self.assertEqual(page.get_attribute("#insetToggle", "aria-expanded"), "false")
        act(page, "window._tws.map.setView([45.9, -122.0], 12, { animate: false })")
        page.click("#insetToggle")
        self.assertTrue(page.is_visible("#insetMap"))
        self.assertEqual(page.get_attribute("#insetToggle", "aria-expanded"), "true")
        self.assert_box_matches_main(page, "after expand")
        self.assertTrue(page.evaluate(FRAME_SHOWN_JS))
        self.assertEqual(self.errors, [])

    def test_layout_does_not_overlap_other_map_ui_desktop_and_mobile(self):
        for width, height in ((1280, 800), (390, 800)):
            with self.subTest(viewport=(width, height)):
                page = self.open_page(width, height)
                page.evaluate(SELECT_JS)
                page.wait_for_selector("#detail.on")
                r = page.evaluate(RECTS_JS)
                w, i = r["wrap"], r["inset"]
                self.assertTrue(i, "inset not rendered")
                self.assertTrue(w[0] <= i[0] and i[2] <= w[2] and w[1] <= i[1] and i[3] <= w[3], f"inset {i} outside map area {w}")
                for other in ("detail", "scale", "zoom", "layers", "attr"):
                    self.assertFalse(overlaps(i, r[other]), f"inset overlaps {other}: {i} vs {r[other]}")
                self.assertTrue(page.evaluate(FRAME_SHOWN_JS))
                self.assert_box_matches_main(page, f"viewport {width}x{height}")
                self.assertEqual(self.errors, [])

    def test_resizing_to_mobile_keeps_frame_and_sync(self):
        page = self.open_page()
        page.set_viewport_size({"width": 390, "height": 800})
        page.wait_for_timeout(400)
        self.assertTrue(page.evaluate(FRAME_SHOWN_JS))
        self.assert_box_matches_main(page, "after resize")

    def test_existing_page_features_still_work(self):
        page = self.open_page()
        self.assertTrue(page.evaluate("() => typeof window._tws.select === 'function' && window._tws.layers.length > 0"))
        page.evaluate(SELECT_JS)
        page.wait_for_selector("#detail.on")
        self.assertGreater(page.locator("#toc .row").count(), 5)
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
