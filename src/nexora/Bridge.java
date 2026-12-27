package nexora;

import android.Manifest;
import android.app.NotificationManager;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.ContentValues;
import android.content.Intent;
import android.content.SharedPreferences;
import android.media.MediaScannerConnection;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.PowerManager;
import android.print.PrintAttributes;
import android.print.PrintManager;
import android.provider.MediaStore;
import android.provider.Settings;
import android.speech.RecognitionListener;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.speech.tts.Voice;
import android.util.Base64;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.widget.Toast;
import io.github.s11901963_spec.nexora.R;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.security.cert.X509Certificate;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** What a page may ask of the phone. Every answer that takes time comes back through Main.tell. */
final class Bridge {
    private final Main m; boolean awake; private TextToSpeech voice; private boolean speaks; private SpeechRecognizer ear;
    Bridge(Main m) { this.m = m; voice = new TextToSpeech(m.getApplicationContext(), s -> { speaks = s == TextToSpeech.SUCCESS; Main.tell("voices", null); }); voice.setOnUtteranceProgressListener(new UtteranceProgressListener() {
        @Override public void onStart(String id) {} @Override public void onDone(String id) { Main.tell("said", JSONObject.quote(id)); } @Override public void onError(String id) { Main.tell("unsaid", JSONObject.quote(id)); } @Override public void onStop(String id, boolean cut) { Main.tell("unsaid", JSONObject.quote(id)); } }); }
    void end() { voice.shutdown(); if (ear != null) ear.destroy(); }
    private static JSONObject of(Object... all) { try { JSONObject o = new JSONObject(); for (int i = 0; i < all.length; i += 2) o.put((String) all[i], all[i + 1]); return o; } catch (JSONException e) { throw new IllegalStateException(e); } }

    // --- Where it works -----------------------------------------------------------------------------------------------------

    @JavascriptInterface public String state() {
        NotificationManager n = m.getSystemService(NotificationManager.class); String version = "", web = ""; long code = 0;
        try { android.content.pm.PackageInfo p = m.getPackageManager().getPackageInfo(m.getPackageName(), 0); version = p.versionName; code = Build.VERSION.SDK_INT >= 28 ? p.getLongVersionCode() : p.versionCode; android.content.pm.PackageInfo w = Build.VERSION.SDK_INT >= 26 ? android.webkit.WebView.getCurrentWebViewPackage() : null; if (w != null) web = w.versionName; } catch (Exception e) { /* then it does not say */ }
        return of("version", version, "code", code, "android", Build.VERSION.RELEASE, "phone", Build.MANUFACTURER + " " + Build.MODEL, "maker", Build.MANUFACTURER.toLowerCase(Locale.ROOT), "engine", web, "mode", Where.mode(m), "at", Where.far(m) ? Where.at(m) : "", "ring", Where.rings(m), "ears", Ring.state, "notes", n.areNotificationsEnabled(),
            "full", Build.VERSION.SDK_INT < 34 || n.canUseFullScreenIntent(), "battery", m.getSystemService(PowerManager.class).isIgnoringBatteryOptimizations(m.getPackageName())).toString();
    }
    @JavascriptInterface public void language(String lang) { if (lang.equals("ar") || lang.equals("en")) Where.kept(m).edit().putString("lang", lang).apply(); }
    @JavascriptInterface public String tongue() { return Where.kept(m).getString("lang", ""); }
    @JavascriptInterface public void settings() { m.runOnUiThread(() -> m.go(m.page("/app"))); }
    /** The platform inside the app, on this phone alone. */
    @JavascriptInterface public void here() { Where.kept(m).edit().putString("mode", "here").apply(); Ring.rest(m); m.runOnUiThread(() -> m.go(Main.HOME)); }
    /** Back to the factory's computer that is known already. */
    @JavascriptInterface public void there() { if (Where.at(m).isEmpty()) return; Where.kept(m).edit().putString("mode", "computer").apply(); if (Where.rings(m)) m.runOnUiThread(() -> Ring.tell(m, Ring.RUN)); m.runOnUiThread(() -> m.go(Where.at(m) + "/")); }
    @JavascriptInterface public void forget() { Where.kept(m).edit().remove("at").remove("print").remove("ring").remove("rung").putString("mode", "").apply(); Ring.rest(m); Main.tell("state", null); }

    /** Goes to the factory's computer at an address. Without a print of its key nothing is sent there: the sixteen signs of its certificate
     *  come back to the page, a person compares them with the computer's screen, and says yes. */
    @JavascriptInterface public void connect(String address, String print, String code) {
        new Thread(() -> {
            Uri u = Uri.parse(address.contains("://") ? address.trim() : "https://" + address.trim()); String host = u.getHost(); if (host == null || !"https".equals(u.getScheme()) || !host.matches("[A-Za-z0-9.-]{1,120}")) { Main.tell("connect", of("wrong", "address").toString()); return; }
            String at = "https://" + host + ":" + (u.getPort() < 0 ? 8443 : u.getPort());
            try {
                if (!print.matches("[0-9a-f]{32}")) { X509Certificate c = Door.look(at); Main.tell("connect", of("at", at, "print", Door.print(c), "spoken", Door.spoken(c), "code", code).toString()); return; }
                javax.net.ssl.HttpsURLConnection to = Door.open(at + "/api/health", print, 9000); int status = to.getResponseCode(); String said = status == 200 ? new String(Door.all(to.getInputStream()), "UTF-8") : ""; to.disconnect(); if (status != 200 && status != 503) { Main.tell("connect", of("wrong", "other").toString()); return; }
                if (code.matches("[A-Za-z0-9_-]{20,80}") && !enter(at, print, code)) { Main.tell("connect", of("wrong", "code").toString()); return; }
                String was = Where.at(m); boolean same = print.equals(Where.print(m)); SharedPreferences.Editor e = Where.kept(m).edit().putString("mode", "computer").putString("print", print); if (!same) e.remove("rung"); e.apply(); if (same && !was.isEmpty() && !was.equals(at)) Seek.move(m, was, at); Where.kept(m).edit().putString("at", at).apply();
                Main.tell("connect", of("ok", true, "at", at, "said", said).toString()); if (Where.rings(m)) m.runOnUiThread(() -> { Ring.rest(m); Ring.tell(m, Ring.RUN); });
                m.runOnUiThread(() -> m.web.postDelayed(() -> m.go(at + "/"), 900));
            } catch (IOException e) { Main.tell("connect", of("wrong", Door.who(e) instanceof Door.Stranger ? "stranger" : "away", "at", at).toString()); }
        }, "connect").start();
    }

    /** Comes in with the code of the picture. It works once, so it is said once, here, and what lets this phone in is kept with the pages' own. */
    private boolean enter(String at, String print, String code) throws IOException {
        javax.net.ssl.HttpsURLConnection to = Door.open(at + "/api/v1/auth/join", print, 12_000);
        try {
            to.setRequestMethod("POST"); to.setRequestProperty("content-type", "application/json"); to.setRequestProperty("x-nexora-client", "web"); to.setDoOutput(true); to.getOutputStream().write(of("code", code).toString().getBytes("UTF-8")); if (to.getResponseCode() != 200) return false;
            android.webkit.CookieManager jar = android.webkit.CookieManager.getInstance(); boolean in = false; for (java.util.Map.Entry<String, List<String>> h : to.getHeaderFields().entrySet()) if ("set-cookie".equalsIgnoreCase(h.getKey())) for (String one : h.getValue()) { jar.setCookie(at + "/", one); in = true; } jar.flush(); return in;
        } finally { to.disconnect(); }
    }

    // --- Ringing --------------------------------------------------------------------------------------------------------------

    private String after = "";
    @JavascriptInterface public void ring(boolean on) { m.runOnUiThread(() -> { if (!on) { Where.kept(m).edit().putBoolean("ring", false).apply(); Ring.rest(m); Main.tell("state", null); } else notes("ring"); }); }
    @JavascriptInterface public void tryRing() { m.runOnUiThread(() -> notes("try")); }
    /** Whoever wants to be rung for has to let the app show notices. */
    private void notes(String then) { after = then; if (Build.VERSION.SDK_INT >= 33 && !m.may(List.of(Manifest.permission.POST_NOTIFICATIONS))) m.requestPermissions(new String[] {Manifest.permission.POST_NOTIFICATIONS}, Main.MAY_TELL); else told(); }
    void told() {
        boolean may = m.getSystemService(NotificationManager.class).areNotificationsEnabled(); String then = after; after = "";
        if (then.equals("ring") && Where.far(m)) { Where.kept(m).edit().putBoolean("ring", may).remove("rung").apply(); if (may) Ring.tell(m, Ring.RUN); } else if (then.equals("try") && may) Ring.tell(m, Ring.TRY);
        if (!may) Toast.makeText(m, Where.word(m, R.string.allow), Toast.LENGTH_LONG).show(); Main.tell("state", null);
    }
    private void ask(String action, boolean mine) { m.runOnUiThread(() -> { Intent i = new Intent(action); if (mine) i.setData(Uri.parse("package:" + m.getPackageName())); try { m.startActivityForResult(i, 9); } catch (ActivityNotFoundException | SecurityException e) { try { m.startActivityForResult(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + m.getPackageName())), 9); } catch (ActivityNotFoundException x) { /* no such page on this phone */ } } }); }
    /** Phones put apps to sleep to save the battery. One that has to ring must be let off. */
    @JavascriptInterface public void battery() { ask(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, true); }
    @JavascriptInterface public void full() { if (Build.VERSION.SDK_INT >= 34) ask(Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT, true); }
    @JavascriptInterface public void details() { ask(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, true); }

    // --- Files, sharing, printing ---------------------------------------------------------------------------------------------

    @JavascriptInterface public void copy(String text) { m.runOnUiThread(() -> m.getSystemService(ClipboardManager.class).setPrimaryClip(ClipData.newPlainText("NEXORA", text))); }
    @JavascriptInterface public void share(String text, String files) {
        try {
            JSONArray all = new JSONArray(files); ArrayList<Uri> them = new ArrayList<>(); String type = null;
            for (int i = 0; i < all.length(); i++) { JSONArray f = all.getJSONArray(i); File at = Files.fresh(m, f.getString(0)); try (OutputStream out = new FileOutputStream(at)) { out.write(Base64.decode(f.getString(2), Base64.DEFAULT)); } them.add(Files.uri(at)); String t = f.getString(1).isEmpty() ? Files.type(at.getName()) : f.getString(1); type = type == null || type.equals(t) ? t : "*/*"; }
            Intent i = new Intent(them.size() > 1 ? Intent.ACTION_SEND_MULTIPLE : Intent.ACTION_SEND).setType(type == null ? "text/plain" : type).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION); if (!text.isEmpty()) i.putExtra(Intent.EXTRA_TEXT, text);
            if (them.size() == 1) i.putExtra(Intent.EXTRA_STREAM, them.get(0)); else if (them.size() > 1) i.putParcelableArrayListExtra(Intent.EXTRA_STREAM, them);
            if (!them.isEmpty()) { ClipData c = ClipData.newRawUri("", them.get(0)); for (int k = 1; k < them.size(); k++) c.addItem(new ClipData.Item(them.get(k))); i.setClipData(c); } m.runOnUiThread(() -> m.startActivity(Intent.createChooser(i, null)));
        } catch (JSONException | IOException | IllegalArgumentException e) { say(R.string.not_saved); }
    }
    private void say(int id, Object... with) { m.runOnUiThread(() -> Toast.makeText(m, Where.word(m, id, with), Toast.LENGTH_LONG).show()); }

    /** Pictures go to the gallery, everything else to Downloads, and a paper is opened at once. */
    @JavascriptInterface public void save(String name, String type, String data) {
        byte[] body = Base64.decode(data, Base64.DEFAULT); String clean = name.replaceAll("[/\\\\\\x00-\\x1f:*?\"<>|]+", " ").trim(), kind = type.split(";")[0].trim(); boolean picture = kind.startsWith("image/") && !kind.contains("svg"); String of = kind.isEmpty() || kind.equals("application/octet-stream") ? Files.type(clean) : kind;
        m.runOnUiThread(() -> m.write(() -> new Thread(() -> {
            try {
                Uri at;
                if (Build.VERSION.SDK_INT >= 29) {
                    ContentValues v = new ContentValues(); v.put(MediaStore.MediaColumns.DISPLAY_NAME, clean); v.put(MediaStore.MediaColumns.MIME_TYPE, of); v.put(MediaStore.MediaColumns.RELATIVE_PATH, picture ? Environment.DIRECTORY_PICTURES + "/NEXORA" : Environment.DIRECTORY_DOWNLOADS); v.put(MediaStore.MediaColumns.IS_PENDING, 1);
                    at = m.getContentResolver().insert(picture ? MediaStore.Images.Media.EXTERNAL_CONTENT_URI : MediaStore.Downloads.EXTERNAL_CONTENT_URI, v); if (at == null) throw new IOException("No place for it"); try (OutputStream out = m.getContentResolver().openOutputStream(at)) { out.write(body); } v.clear(); v.put(MediaStore.MediaColumns.IS_PENDING, 0); m.getContentResolver().update(at, v, null, null);
                } else {
                    File d = Environment.getExternalStoragePublicDirectory(picture ? Environment.DIRECTORY_PICTURES : Environment.DIRECTORY_DOWNLOADS); d.mkdirs(); int dot = clean.lastIndexOf('.'); File f = new File(d, clean); for (int k = 2; f.exists(); k++) f = new File(d, dot < 0 ? clean + " " + k : clean.substring(0, dot) + " " + k + clean.substring(dot)); try (OutputStream out = new FileOutputStream(f)) { out.write(body); }
                    MediaScannerConnection.scanFile(m, new String[] {f.getPath()}, new String[] {of}, null); File mine = Files.fresh(m, clean); try (OutputStream out = new FileOutputStream(mine)) { out.write(body); } at = Files.uri(mine);
                }
                if (picture) say(R.string.saved_picture); else say(R.string.saved, clean); Uri there = at; Main.tell("saved", of("name", clean, "type", of).toString());
                if (of.equals("application/pdf")) m.runOnUiThread(() -> { try { m.startActivity(new Intent(Intent.ACTION_VIEW).setDataAndType(there, of).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)); } catch (ActivityNotFoundException | SecurityException e) { /* it lies in Downloads all the same */ } });
            } catch (IOException | RuntimeException e) { say(R.string.not_saved); }
        }, "save").start()));
    }
    @JavascriptInterface public void print(String name) { m.runOnUiThread(() -> m.getSystemService(PrintManager.class).print(name.isEmpty() ? "NEXORA" : name, m.web.createPrintDocumentAdapter(name.isEmpty() ? "NEXORA" : name), new PrintAttributes.Builder().setMediaSize(PrintAttributes.MediaSize.ISO_A4).build())); }
    @JavascriptInterface public void awake(boolean on) { m.runOnUiThread(() -> { awake = on; if (on) m.getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON); else m.getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON); }); }

    // --- Voice ------------------------------------------------------------------------------------------------------------------

    @JavascriptInterface public String voices() {
        JSONArray all = new JSONArray(); if (speaks) try { for (Voice v : voice.getVoices()) if (!v.isNetworkConnectionRequired() && !v.getFeatures().contains(TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED)) all.put(of("name", v.getName(), "lang", v.getLocale().toLanguageTag())); } catch (RuntimeException e) { /* some phones have a voice and do not say which */ } return all.toString();
    }
    @JavascriptInterface public void say(String id, String text, String lang, float rate) { if (!speaks || voice.setLanguage(Locale.forLanguageTag(lang)) < TextToSpeech.LANG_AVAILABLE) { Main.tell("unsaid", JSONObject.quote(id)); return; } voice.setSpeechRate(rate); voice.speak(text, TextToSpeech.QUEUE_ADD, new Bundle(), id); }
    @JavascriptInterface public void hush() { voice.stop(); }

    /** Whether the phone writes down what is said to it. */
    @JavascriptInterface public boolean hears() { return SpeechRecognizer.isRecognitionAvailable(m); }
    @JavascriptInterface public void listen(String lang) { m.runOnUiThread(() -> { if (m.may(List.of(Manifest.permission.RECORD_AUDIO))) hear(lang); else { m.requestPermissions(new String[] {Manifest.permission.RECORD_AUDIO}, 8); Main.tell("heard", of("end", "not-allowed").toString()); } }); }
    @JavascriptInterface public void enough() { m.runOnUiThread(() -> { if (ear != null) ear.stopListening(); }); }
    private void hear(String lang) {
        if (ear != null) ear.destroy(); ear = SpeechRecognizer.createSpeechRecognizer(m);
        ear.setRecognitionListener(new RecognitionListener() {
            private void said(Bundle b, boolean whole) { List<String> all = b == null ? null : b.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION); if (all != null && !all.isEmpty() && !all.get(0).isEmpty()) Main.tell("heard", of("text", all.get(0), "whole", whole).toString()); }
            @Override public void onPartialResults(Bundle b) { said(b, false); } @Override public void onResults(Bundle b) { said(b, true); Main.tell("heard", of("end", "").toString()); } @Override public void onError(int e) { Main.tell("heard", of("end", e == SpeechRecognizer.ERROR_NO_MATCH || e == SpeechRecognizer.ERROR_SPEECH_TIMEOUT ? "no-speech" : e == SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS ? "not-allowed" : "network").toString()); }
            @Override public void onReadyForSpeech(Bundle b) {} @Override public void onBeginningOfSpeech() {} @Override public void onRmsChanged(float v) {} @Override public void onBufferReceived(byte[] b) {} @Override public void onEndOfSpeech() {} @Override public void onEvent(int e, Bundle b) {}
        });
        ear.startListening(new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM).putExtra(RecognizerIntent.EXTRA_LANGUAGE, lang).putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true).putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1));
    }
}
