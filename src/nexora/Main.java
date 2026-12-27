package nexora;

import android.Manifest;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Insets;
import android.net.Uri;
import android.net.http.SslCertificate;
import android.net.http.SslError;
import android.os.Build;
import android.os.Bundle;
import android.provider.MediaStore;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.PermissionRequest;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.ServiceWorkerClient;
import android.webkit.ServiceWorkerController;
import android.webkit.SslErrorHandler;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.Toast;
import io.github.s11901963_spec.nexora.R;
import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.cert.X509Certificate;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import javax.net.ssl.HttpsURLConnection;
import org.json.JSONObject;

/** The window. It shows the platform that lies inside the app, or the one on the factory's computer, and gives either what a phone has: camera,
 *  microphone, voice, files, sharing, printing. Nothing else is ever opened in it: other addresses go to the phone's browser. */
public final class Main extends Activity {
    static final String HOST = "s11901963-spec.github.io", ROOT = "/wonba/", HOME = "https://" + HOST + ROOT;
    static final int PAGE = 0xff0a2126, CHOOSE = 1, MAY = 2, MAY_SHOOT = 3, MAY_TELL = 4, MAY_WRITE = 5;
    private static Main shown;

    WebView web; private FrameLayout root; private View full; private WebChromeClient.CustomViewCallback leave; private ValueCallback<Uri[]> chosen; private File shot; private PermissionRequest asks; private WebChromeClient.FileChooserParams wants; private Bridge bridge; private Runnable written;

    /** A word to the page, from wherever in the app. */
    static void tell(String kind, String json) { Main m = shown; if (m != null) m.runOnUiThread(() -> { if (m.web != null) m.web.evaluateJavascript("window.nexoraApp&&nexoraApp.told(" + JSONObject.quote(kind) + "," + (json == null ? "null" : json) + ")", null); }); }

    @Override protected void onCreate(Bundle kept) {
        super.onCreate(kept); shown = this; root = new FrameLayout(this); root.setBackgroundColor(PAGE); setContentView(root);
        if (Build.VERSION.SDK_INT >= 30) {
            getWindow().setDecorFitsSystemWindows(false);
            root.setOnApplyWindowInsetsListener((v, i) -> { Insets s = i.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout()), k = i.getInsets(WindowInsets.Type.ime()); if (full == null) v.setPadding(s.left, s.top, s.right, Math.max(s.bottom, k.bottom)); else v.setPadding(0, 0, 0, 0); return WindowInsets.CONSUMED; });
        }
        bridge = new Bridge(this); make(); open(getIntent());
        if (Where.rings(this)) Ring.tell(this, Ring.RUN);
    }
    @Override protected void onNewIntent(Intent i) { super.onNewIntent(i); setIntent(i); if (i.getStringExtra("page") != null) open(i); }
    @Override protected void onDestroy() { if (shown == this) shown = null; bridge.end(); if (web != null) { root.removeView(web); web.destroy(); web = null; } super.onDestroy(); }
    @Override protected void onPause() { super.onPause(); tell("pause", null); CookieManager.getInstance().flush(); }
    @Override protected void onResume() { super.onResume(); tell("state", null); }

    // --- Which page ---------------------------------------------------------------------------------------------------------

    /** The address of a page of the platform, where this phone works. */
    String page(String path) { return path.equals("/app") || !Where.far(this) ? HOME + (path.equals("/") ? "" : "#" + path) : Where.at(this) + path; }
    private void open(Intent i) {
        String path = i == null ? null : i.getStringExtra("page"); if (path == null || !path.startsWith("/")) path = Where.mode(this).isEmpty() ? "/app" : "/"; go(page(path));
    }
    /** In the platform that lies inside the app another page is only another word after the “#”: what runs goes on running. */
    void go(String url) {
        String at = web.getUrl(); if (at != null && at.startsWith(HOME) && url.startsWith(HOME)) web.evaluateJavascript("location.hash=" + JSONObject.quote(url.contains("#") ? url.substring(url.indexOf('#')) : "#/"), null); else web.loadUrl(url);
    }
    boolean ours(Uri u) { return u != null && "https".equals(u.getScheme()) && ((HOST.equals(u.getHost()) && String.valueOf(u.getPath()).startsWith(ROOT)) || computer(u)); }
    boolean computer(Uri u) { return u != null && Where.far(this) && u.toString().startsWith(Where.at(this) + "/"); }

    // --- The window -----------------------------------------------------------------------------------------------------------

    private void make() {
        web = new WebView(this); web.setBackgroundColor(PAGE); web.setOverScrollMode(View.OVER_SCROLL_NEVER); root.addView(web, 0, new FrameLayout.LayoutParams(-1, -1)); WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true); s.setDomStorageEnabled(true); s.setMediaPlaybackRequiresUserGesture(false); s.setAllowFileAccess(false); s.setSupportMultipleWindows(false); s.setBuiltInZoomControls(false); s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, false); // what the engine beside the page asks for goes through the other of these two
        ServiceWorkerController.getInstance().setServiceWorkerClient(new ServiceWorkerClient() { @Override public WebResourceResponse shouldInterceptRequest(WebResourceRequest r) { return found(r); } });
        web.addJavascriptInterface(bridge, "NexoraApp"); web.setWebViewClient(new Client()); web.setWebChromeClient(new Chrome());
        web.setDownloadListener((url, agent, how, type, size) -> { if (url.startsWith("https:") && ours(Uri.parse(url))) web.evaluateJavascript("window.nexoraApp&&nexoraApp.fetch(" + JSONObject.quote(url) + ")", null); else out(Uri.parse(url)); });
    }
    void out(Uri u) { try { startActivity(new Intent(Intent.ACTION_VIEW, u).addCategory(Intent.CATEGORY_BROWSABLE)); } catch (ActivityNotFoundException | SecurityException e) { Toast.makeText(this, Where.word(this, R.string.nothing_opens), Toast.LENGTH_LONG).show(); } }

    @SuppressWarnings("deprecation") @Override public void onBackPressed() { if (full != null) leave.onCustomViewHidden(); else if (web != null && web.canGoBack()) web.goBack(); else moveTaskToBack(true); }

    private static final Map<String, String> TYPES = new HashMap<>();
    static { for (String[] t : new String[][] {{"html", "text/html"}, {"js", "text/javascript"}, {"mjs", "text/javascript"}, {"css", "text/css"}, {"json", "application/json"}, {"webmanifest", "application/manifest+json"}, {"wasm", "application/wasm"}, {"svg", "image/svg+xml"}, {"png", "image/png"}, {"jpg", "image/jpeg"}, {"webp", "image/webp"}, {"ico", "image/x-icon"}, {"woff2", "font/woff2"}, {"csv", "text/csv"}, {"txt", "text/plain"}, {"mp4", "video/mp4"}}) TYPES.put(t[0], t[1]); }

    private WebResourceResponse answer(int status, String word, String type, Map<String, String> head, java.io.InputStream in) { return new WebResourceResponse(type, type.startsWith("text/") || type.endsWith("json") ? "utf-8" : null, status, word, head, in); }
    /** A file of the platform that lies inside the app. What does not lie here comes from the site, when there is internet. */
    private WebResourceResponse inside(String name) {
        if (name.isEmpty()) name = "index.html"; if (name.equals("installers.json")) return null; // that one says which version is new, so it has to be asked for
        Map<String, String> head = new HashMap<>(); boolean fixed = name.startsWith("assets/") || name.startsWith("engine/") || name.startsWith("code/"); head.put("Cache-Control", fixed ? "max-age=31536000, immutable" : "no-store");
        try { return answer(200, "OK", TYPES.getOrDefault(name.substring(name.lastIndexOf('.') + 1), "application/octet-stream"), head, getAssets().open("www/" + name)); } catch (IOException e) { return name.equals("sw.js") ? answer(404, "Not found", "text/plain", head, new ByteArrayInputStream(new byte[0])) : null; }
    }
    /** The first file of the platform on the factory's computer, with one line added, so that it finds what this phone has. */
    private WebResourceResponse there(String url, Map<String, String> asked) {
        HttpsURLConnection c = null; Map<String, String> head = new HashMap<>(); head.put("Cache-Control", "no-store");
        try {
            c = Door.open(url, Where.print(this), 20_000); String cookie = CookieManager.getInstance().getCookie(url); if (cookie != null) c.setRequestProperty("cookie", cookie); for (Map.Entry<String, String> h : asked.entrySet()) if (h.getKey().toLowerCase(java.util.Locale.ROOT).startsWith("accept")) c.setRequestProperty(h.getKey(), h.getKey().equalsIgnoreCase("accept-encoding") ? "identity" : h.getValue());
            int status = c.getResponseCode(); String type = String.valueOf(c.getContentType()); if (status >= 300 && status < 400) return null; java.io.InputStream in = status < 400 ? c.getInputStream() : c.getErrorStream(); byte[] body = in == null ? new byte[0] : Door.all(in);
            for (String h : new String[] {"content-security-policy", "permissions-policy", "referrer-policy", "x-content-type-options", "content-disposition"}) if (c.getHeaderField(h) != null) head.put(h, c.getHeaderField(h));
            if (type.startsWith("text/html")) body = new String(body, StandardCharsets.UTF_8).replaceFirst("(?i)<head>", "<head><script src=\"/nexora-app.js\"></script>").getBytes(StandardCharsets.UTF_8);
            return answer(status, c.getResponseMessage() == null || c.getResponseMessage().isEmpty() ? "OK" : c.getResponseMessage(), type.split(";")[0].trim(), head, new ByteArrayInputStream(body));
        } catch (IOException e) {
            String why = Door.who(e) instanceof Door.Stranger ? "stranger" : "away";
            return answer(200, "OK", "text/html", head, new ByteArrayInputStream(("<!doctype html><meta charset=utf-8><style>html{background:#0a2126}</style><script>location.replace(" + JSONObject.quote(HOME + "#/app?lost=" + why) + ")</script>").getBytes(StandardCharsets.UTF_8)));
        } finally { if (c != null) c.disconnect(); }
    }

    /** What a page, or a program that runs beside it, asks for: from inside the app, or from the factory's computer. */
    private WebResourceResponse found(WebResourceRequest r) {
        Uri u = r.getUrl(); if (android.util.Log.isLoggable("nexora", android.util.Log.DEBUG)) android.util.Log.d("nexora", r.getMethod() + " " + u.getPath() + " " + r.getRequestHeaders().get("Accept")); if (!"GET".equals(r.getMethod()) || !"https".equals(u.getScheme())) return null; String path = String.valueOf(u.getPath());
        if (HOST.equals(u.getHost()) && path.startsWith(ROOT)) return inside(path.substring(ROOT.length()));
        if (computer(u)) { if (path.equals("/nexora-app.js")) return inside("app.js"); if (r.isForMainFrame() && !path.startsWith("/api/")) return there(u.toString(), r.getRequestHeaders()); }
        return null;
    }

    private final class Client extends WebViewClient {
        @Override public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest r) { return found(r); }
        @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) { if (ours(r.getUrl()) || !r.isForMainFrame()) return false; out(r.getUrl()); return true; }
        /** The factory's computer vouches for itself. It is let through only when it holds the key that stood in the picture. */
        @Override public void onReceivedSslError(WebView v, SslErrorHandler h, SslError e) {
            X509Certificate of = null; try { SslCertificate c = e.getCertificate(); if (Build.VERSION.SDK_INT >= 29) of = c.getX509Certificate(); else { byte[] b = SslCertificate.saveState(c).getByteArray("x509-certificate"); of = (X509Certificate) java.security.cert.CertificateFactory.getInstance("X.509").generateCertificate(new ByteArrayInputStream(b)); } } catch (Exception x) { /* then it is nobody */ }
            String at = Where.at(Main.this), url = e.getUrl().replaceFirst("^wss:", "https:"); if (of != null && Where.far(Main.this) && (url + "/").startsWith(at + "/") && Door.print(of).equals(Where.print(Main.this))) h.proceed(); else h.cancel();
        }
        @Override public void onPageStarted(WebView v, String url, android.graphics.Bitmap icon) { android.util.Log.i("nexora", "page " + Uri.parse(url).getAuthority() + Uri.parse(url).getPath()); }
        @Override public void onPageFinished(WebView v, String url) { CookieManager.getInstance().flush(); }
        /** The page took more memory than this phone had to give. It is opened anew; what was told is kept. */
        @Override public boolean onRenderProcessGone(WebView v, RenderProcessGoneDetail d) { android.util.Log.w("nexora", "the page was opened anew, " + (d.didCrash() ? "it fell over" : "the memory was needed")); String at = v.getUrl(); root.removeView(v); v.destroy(); make(); web.loadUrl(at != null && ours(Uri.parse(at)) ? at : page("/")); return true; }
    }

    private final class Chrome extends WebChromeClient {
        @Override public void onPermissionRequest(PermissionRequest r) { runOnUiThread(() -> {
            List<String> need = new ArrayList<>(); if (!ours(Uri.parse(r.getOrigin() + (String.valueOf(r.getOrigin().getHost()).equals(HOST) ? ROOT.substring(1) : "")))) { r.deny(); return; }
            for (String x : r.getResources()) if (x.equals(PermissionRequest.RESOURCE_VIDEO_CAPTURE)) need.add(Manifest.permission.CAMERA); else if (x.equals(PermissionRequest.RESOURCE_AUDIO_CAPTURE)) need.add(Manifest.permission.RECORD_AUDIO); else { r.deny(); return; }
            if (may(need)) r.grant(r.getResources()); else { if (asks != null) asks.deny(); asks = r; requestPermissions(need.toArray(new String[0]), MAY); }
        }); }
        @Override public void onPermissionRequestCanceled(PermissionRequest r) { if (asks == r) asks = null; }
        @Override public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> to, FileChooserParams p) {
            if (chosen != null) chosen.onReceiveValue(null); chosen = to; wants = p; boolean picture = false; for (String t : p.getAcceptTypes()) picture |= t.startsWith("image"); 
            if (picture && !may(List.of(Manifest.permission.CAMERA))) requestPermissions(new String[] {Manifest.permission.CAMERA}, MAY_SHOOT); else choose(picture); return true;
        }
        @Override public void onShowCustomView(View v, CustomViewCallback back) {
            if (full != null) { back.onCustomViewHidden(); return; } full = v; leave = back; web.setVisibility(View.GONE); root.addView(v, new FrameLayout.LayoutParams(-1, -1)); getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON); bars(false);
        }
        @Override public void onHideCustomView() { if (full == null) return; root.removeView(full); full = null; leave = null; web.setVisibility(View.VISIBLE); if (!bridge.awake) getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON); bars(true); }
    }
    @SuppressWarnings("deprecation") private void bars(boolean on) {
        if (Build.VERSION.SDK_INT >= 30) { WindowInsetsController c = getWindow().getInsetsController(); if (c != null) { c.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE); if (on) c.show(WindowInsets.Type.systemBars()); else c.hide(WindowInsets.Type.systemBars()); } root.requestApplyInsets(); }
        else getWindow().getDecorView().setSystemUiVisibility(on ? 0 : View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
    }

    // --- What a person is asked ---------------------------------------------------------------------------------------------

    boolean may(List<String> all) { for (String p : all) if (checkSelfPermission(p) != PackageManager.PERMISSION_GRANTED) return false; return true; }
    /** A picture from the camera or from the phone, or a file. */
    private void choose(boolean picture) {
        Intent files = wants.createIntent(); if (wants.getMode() == WebChromeClient.FileChooserParams.MODE_OPEN_MULTIPLE) files.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true); Intent camera = null; shot = null;
        if (picture && may(List.of(Manifest.permission.CAMERA))) { shot = Files.fresh(this, "picture.jpg"); Uri at = Files.uri(shot); camera = new Intent(MediaStore.ACTION_IMAGE_CAPTURE).putExtra(MediaStore.EXTRA_OUTPUT, at).addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION | Intent.FLAG_GRANT_READ_URI_PERMISSION); camera.setClipData(ClipData.newRawUri("", at)); }
        try { if (camera != null && wants.isCaptureEnabled()) { try { startActivityForResult(camera, CHOOSE); return; } catch (ActivityNotFoundException e) { camera = null; } }
            Intent ask = Intent.createChooser(files, null); if (camera != null) ask.putExtra(Intent.EXTRA_INITIAL_INTENTS, new Intent[] {camera}); startActivityForResult(ask, CHOOSE);
        } catch (ActivityNotFoundException e) { given(null); }
    }
    private void given(Uri[] all) { if (chosen != null) chosen.onReceiveValue(all); chosen = null; wants = null; }
    @Override protected void onActivityResult(int what, int how, Intent back) {
        super.onActivityResult(what, how, back); if (what != CHOOSE) { tell("state", null); return; } if (how != RESULT_OK) { given(null); return; } List<Uri> all = new ArrayList<>();
        if (back != null && back.getClipData() != null) for (int i = 0; i < back.getClipData().getItemCount(); i++) { Uri u = back.getClipData().getItemAt(i).getUri(); if (u != null) all.add(u); } else if (back != null && back.getData() != null) all.add(back.getData());
        all.removeIf(u -> !"content".equals(u.getScheme())); if (all.isEmpty() && shot != null && shot.length() > 0) all.add(Files.uri(shot)); given(all.isEmpty() ? null : all.toArray(new Uri[0]));
    }
    @Override public void onRequestPermissionsResult(int what, String[] names, int[] said) {
        super.onRequestPermissionsResult(what, names, said); boolean yes = said.length > 0; for (int s : said) yes &= s == PackageManager.PERMISSION_GRANTED;
        if (what == MAY && asks != null) { PermissionRequest r = asks; asks = null; if (yes) r.grant(r.getResources()); else { r.deny(); Toast.makeText(this, Where.word(this, R.string.allow), Toast.LENGTH_LONG).show(); } }
        else if (what == MAY_SHOOT && wants != null) choose(true); else if (what == MAY_TELL) bridge.told(); else if (what == MAY_WRITE && written != null) { Runnable then = written; written = null; if (yes) then.run(); }
    }
    void write(Runnable then) { if (Build.VERSION.SDK_INT >= 29 || may(List.of(Manifest.permission.WRITE_EXTERNAL_STORAGE))) then.run(); else { written = then; requestPermissions(new String[] {Manifest.permission.WRITE_EXTERNAL_STORAGE}, MAY_WRITE); } }
}
