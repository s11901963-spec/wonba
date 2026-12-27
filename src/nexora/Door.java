package nexora;

import android.content.Context;
import android.webkit.CookieManager;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.Proxy;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;
import org.json.JSONException;
import org.json.JSONObject;

/** The way to the factory's computer. It made its own certificate, so no authority vouches for it. It is known by its key: the print of
 *  that key stands in the picture on its screen, and whoever cannot show the same key gets no word out of this phone. */
final class Door {
    private Door() {}

    static final class Refused extends IOException { final int status; Refused(int status) { super("HTTP " + status); this.status = status; } }
    static final class Stranger extends IOException { Stranger(Throwable why) { super("Another computer answers at this address", why); } }

    static String hex(byte[] of, int most) { StringBuilder s = new StringBuilder(); for (byte b : of) { if (s.length() >= most) break; s.append(String.format("%02x", b)); } return s.toString(); }
    static byte[] sum(byte[] of) { try { return MessageDigest.getInstance("SHA-256").digest(of); } catch (GeneralSecurityException e) { throw new IllegalStateException(e); } }
    /** The print of a computer's key, as the platform writes it: half of the SHA-256 of its public key. */
    static String print(X509Certificate of) { return hex(sum(of.getPublicKey().getEncoded()), 32); }
    /** The sixteen signs that stand beside the picture on the computer's screen, to be compared by eye. */
    static String spoken(X509Certificate of) { try { return hex(sum(of.getEncoded()), 16).toUpperCase(java.util.Locale.ROOT).replaceAll("(.{4})(?=.)", "$1 "); } catch (CertificateException e) { return ""; } }

    /** Trusts one key and nothing else; with `seen`, trusts nobody and only says who answered. */
    private static final class One implements X509TrustManager {
        final String print; final X509Certificate[] seen;
        One(String print, X509Certificate[] seen) { this.print = print; this.seen = seen; }
        public void checkClientTrusted(X509Certificate[] chain, String how) throws CertificateException { throw new CertificateException("Nobody comes in here"); }
        public void checkServerTrusted(X509Certificate[] chain, String how) throws CertificateException {
            if (seen != null) { seen[0] = chain[0]; throw new CertificateException("Only looked at"); }
            if (print.length() != 32 || !MessageDigest.isEqual(print.getBytes(StandardCharsets.US_ASCII), Door.print(chain[0]).getBytes(StandardCharsets.US_ASCII))) throw new CertificateException("Another key");
        }
        public X509Certificate[] getAcceptedIssuers() { return new X509Certificate[0]; }
    }

    private static HttpsURLConnection to(String url, X509TrustManager trust, int wait) throws IOException {
        HttpsURLConnection c = (HttpsURLConnection) new URL(url).openConnection(Proxy.NO_PROXY);
        try { SSLContext s = SSLContext.getInstance("TLS"); s.init(null, new TrustManager[] {trust}, null); c.setSSLSocketFactory(s.getSocketFactory()); } catch (GeneralSecurityException e) { throw new IOException(e); }
        c.setHostnameVerifier((name, session) -> true); // the key has been checked, which says more than a name: a computer in a factory has none
        c.setConnectTimeout(Math.min(wait, 7000)); c.setReadTimeout(wait); c.setInstanceFollowRedirects(false); c.setUseCaches(false);
        return c;
    }
    static HttpsURLConnection open(String url, String print, int wait) throws IOException { return to(url, new One(print, null), wait); }

    /** Whose certificate answers at an address. Nothing is sent there. */
    static X509Certificate look(String at) throws IOException {
        X509Certificate[] seen = new X509Certificate[1]; HttpsURLConnection c = to(at + "/api/health", new One("", seen), 7000);
        try { c.connect(); } catch (IOException e) { if (seen[0] == null) throw e; } finally { c.disconnect(); }
        if (seen[0] == null) throw new IOException("No certificate"); return seen[0];
    }

    static byte[] all(InputStream in) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream(); byte[] b = new byte[65536]; for (int n; (n = in.read(b)) > 0; ) out.write(b, 0, n); in.close(); return out.toByteArray();
    }
    static IOException who(IOException e) { for (Throwable t = e; t != null; t = t.getCause()) if (t instanceof CertificateException) return new Stranger(e); return e; }

    /** Asks the computer something in the name of whoever is signed in on this phone. */
    static JSONObject ask(Context c, String method, String path, String body, int wait) throws IOException {
        String at = Where.at(c), cookie = CookieManager.getInstance().getCookie(at + "/"); HttpsURLConnection to = open(at + path, Where.print(c), wait);
        try {
            to.setRequestMethod(method); to.setRequestProperty("accept", "application/json"); to.setRequestProperty("x-nexora-client", "web"); if (cookie != null) to.setRequestProperty("cookie", cookie);
            if (body != null) { to.setDoOutput(true); to.setRequestProperty("content-type", "application/json"); to.getOutputStream().write(body.getBytes(StandardCharsets.UTF_8)); }
            int status = to.getResponseCode(); if (status < 200 || status > 299) throw new Refused(status);
            String said = new String(all(to.getInputStream()), StandardCharsets.UTF_8); return said.isEmpty() ? new JSONObject() : new JSONObject(said);
        } catch (JSONException e) { throw new IOException(e); } catch (Refused e) { throw e; } catch (IOException e) { throw who(e); } finally { to.disconnect(); }
    }
}
