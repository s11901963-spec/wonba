package nexora;

import android.content.Context;
import android.net.ConnectivityManager;
import android.net.LinkAddress;
import android.net.LinkProperties;
import android.net.Uri;
import android.webkit.CookieManager;
import java.net.HttpURLConnection;
import java.net.Inet4Address;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import javax.net.ssl.HttpsURLConnection;

/** The factory's computer may get another address overnight. This asks the neighbours in the same small network, one by one, whether one of
 *  them holds the same key. Whoever holds another one is told nothing. */
final class Seek {
    private Seek() {}
    private static long last;

    static synchronized boolean found(Context c) {
        if (System.currentTimeMillis() - last < 120_000) return false; last = System.currentTimeMillis();
        String at = Where.at(c), print = Where.print(c); Uri was = Uri.parse(at); int port = was.getPort() < 0 ? 443 : was.getPort(); byte[] me = mine(c); if (me == null || print.isEmpty()) return false;
        AtomicReference<String> there = new AtomicReference<>(); ExecutorService many = Executors.newFixedThreadPool(32);
        for (int i = 1; i < 255; i++) {
            if (i == (me[3] & 255)) continue; String host = (me[0] & 255) + "." + (me[1] & 255) + "." + (me[2] & 255) + "." + i;
            many.execute(() -> { if (there.get() != null) return; try (Socket s = new Socket()) { s.connect(new InetSocketAddress(host, port), 900); } catch (java.io.IOException e) { return; }
                HttpsURLConnection to = null; try { to = Door.open("https://" + host + ":" + port + "/api/health", print, 4000); if (to.getResponseCode() == HttpURLConnection.HTTP_OK) there.compareAndSet(null, "https://" + host + ":" + port); } catch (java.io.IOException e) { /* somebody else */ } finally { if (to != null) to.disconnect(); } });
        }
        many.shutdown(); try { many.awaitTermination(25, TimeUnit.SECONDS); } catch (InterruptedException e) { Thread.currentThread().interrupt(); } many.shutdownNow();
        String now = there.get(); if (now == null || now.equals(at)) return false; move(c, at, now); return true;
    }
    /** Who is signed in stays signed in: it is the same computer. */
    static void move(Context c, String from, String to) {
        CookieManager jar = CookieManager.getInstance(); String all = jar.getCookie(from + "/");
        if (all != null) for (String one : all.split(";\\s*")) jar.setCookie(to + "/", one + "; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age=15552000");
        jar.flush(); Where.kept(c).edit().putString("at", to).apply(); Main.tell("moved", null);
    }
    private static byte[] mine(Context c) {
        ConnectivityManager m = c.getSystemService(ConnectivityManager.class); LinkProperties of = m.getLinkProperties(m.getActiveNetwork()); if (of == null) return null;
        for (LinkAddress a : of.getLinkAddresses()) if (a.getAddress() instanceof Inet4Address && a.getAddress().isSiteLocalAddress()) return a.getAddress().getAddress();
        return null;
    }
}
