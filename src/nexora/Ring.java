package nexora;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.media.AudioAttributes;
import android.media.AudioManager;
import android.media.MediaPlayer;
import android.net.ConnectivityManager;
import android.net.Network;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;
import android.os.VibrationEffect;
import android.os.Vibrator;
import io.github.s11901963_spec.nexora.R;
import java.io.IOException;
import java.time.Instant;
import java.util.ArrayDeque;
import java.util.HashSet;
import java.util.Set;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Holds on to the factory's computer while the phone is in a pocket, and rings when a machine stands still and nobody goes there yet. */
public final class Ring extends Service implements Runnable {
    static final String RUN = "run", QUIET = "quiet", TRY = "try";
    static final int STANDING = 1, ALARM = 2; static final long LASTS = 180_000;

    /** A machine that stands still. */
    static final class Job {
        final String id, machine, number, name, place, title, helps; final long at; final boolean trial;
        Job(JSONObject o) throws JSONException {
            JSONObject m = o.getJSONObject("machine"); id = o.getString("id"); machine = m.getString("id"); number = m.optString("number"); name = m.optString("name"); place = m.optString("place"); title = o.optString("title"); helps = o.optString("helps"); trial = false;
            long t; try { t = Instant.parse(o.getString("at")).toEpochMilli(); } catch (RuntimeException e) { t = System.currentTimeMillis(); } at = t;
        }
        Job(Context c) { id = "trial"; machine = ""; number = "7"; name = Where.word(c, R.string.trial_name); place = ""; title = Where.word(c, R.string.trial_title); helps = ""; at = System.currentTimeMillis(); trial = true; }
    }

    static volatile String state = ""; // "" at rest, "ok", "away", "out": signed out, "old": the platform there cannot do this yet
    static volatile Job now;

    static void tell(Context c, String what) { c.startForegroundService(new Intent(c, Ring.class).setAction(what)); }
    static void rest(Context c) { c.stopService(new Intent(c, Ring.class)); }

    private final Handler main = new Handler(Looper.getMainLooper()); private final Object nap = new Object(); private final ArrayDeque<Job> next = new ArrayDeque<>();
    private final Runnable end = () -> hush(false);
    private volatile boolean on; private Thread thread; private MediaPlayer player; private PowerManager.WakeLock awake; private ConnectivityManager.NetworkCallback net;

    @Override public IBinder onBind(Intent i) { return null; }
    @Override public void onCreate() {
        super.onCreate(); NotificationManager n = getSystemService(NotificationManager.class);
        NotificationChannel low = new NotificationChannel("standing", Where.word(this, R.string.ch_standing), NotificationManager.IMPORTANCE_LOW); low.setShowBadge(false); n.createNotificationChannel(low);
        NotificationChannel high = new NotificationChannel("alarm", Where.word(this, R.string.ch_alarm), NotificationManager.IMPORTANCE_HIGH); high.setSound(null, null); high.enableVibration(false); high.setLockscreenVisibility(Notification.VISIBILITY_PUBLIC); high.setBypassDnd(true); n.createNotificationChannel(high);
        awake = getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "nexora:ring"); awake.setReferenceCounted(false);
        net = new ConnectivityManager.NetworkCallback() { @Override public void onAvailable(Network of) { synchronized (nap) { nap.notifyAll(); } } };
        getSystemService(ConnectivityManager.class).registerDefaultNetworkCallback(net);
    }

    @Override public int onStartCommand(Intent i, int flags, int id) {
        stand(); String what = i == null || i.getAction() == null ? RUN : i.getAction(); boolean rings = Where.rings(this);
        if (what.equals(QUIET)) hush(true); else if (what.equals(TRY)) main.postDelayed(() -> ring(new Job(this)), 5000);
        if (rings && thread == null) { on = true; thread = new Thread(this, "ring"); thread.start(); }
        if (!rings && !what.equals(TRY) && now == null) stopSelf();
        return rings ? START_STICKY : START_NOT_STICKY;
    }
    @Override public void onDestroy() {
        on = false; if (thread != null) thread.interrupt(); main.removeCallbacksAndMessages(null); next.clear(); silence(); now = null; state = "";
        try { getSystemService(ConnectivityManager.class).unregisterNetworkCallback(net); } catch (RuntimeException e) { /* it was never there */ } Alarm.draw(); super.onDestroy();
    }

    // --- Listening -----------------------------------------------------------------------------------------------------------

    @Override public void run() {
        long pause = 2000; int away = 0; String mark = "-"; Set<String> rung = new HashSet<>(Where.kept(this).getStringSet("rung", new HashSet<>()));
        while (on) {
            try {
                JSONObject told = Door.ask(this, "GET", "/api/v1/upkeep/ring?wait=45&lang=" + (Where.arabic(this) ? "ar" : "en") + "&have=" + mark, null, 65_000);
                awake.acquire(20_000); pause = 2000; away = 0; mark = told.optString("mark"); become("ok"); heard(told.getJSONArray("jobs"), rung);
            } catch (Door.Refused e) {
                become(e.status == 401 || e.status == 403 ? "out" : e.status == 404 ? "old" : "away"); mark = "-"; rest(60_000);
            } catch (IOException | JSONException | RuntimeException e) {
                if (!on) return; become("away"); mark = "-"; if (++away % 4 == 0 && Seek.found(this)) pause = 500; rest(pause); pause = Math.min(60_000, pause * 2);
            }
        }
    }
    private void rest(long ms) { synchronized (nap) { try { nap.wait(ms); } catch (InterruptedException e) { Thread.currentThread().interrupt(); on = false; } } }
    private void become(String s) { if (s.equals(state)) return; state = s; main.post(() -> { if (on) getSystemService(NotificationManager.class).notify(STANDING, standing()); Main.tell("ring", null); }); }

    private void heard(JSONArray jobs, Set<String> rung) throws JSONException {
        Set<String> open = new HashSet<>(); ArrayDeque<Job> fresh = new ArrayDeque<>();
        for (int i = 0; i < jobs.length(); i++) { Job j = new Job(jobs.getJSONObject(i)); open.add(j.id); if (!rung.contains(j.id)) fresh.add(j); }
        rung.retainAll(open); rung.addAll(open); Where.kept(this).edit().putStringSet("rung", new HashSet<>(rung)).apply();
        main.post(() -> {
            next.removeIf(j -> !open.contains(j.id)); next.addAll(fresh);
            if (now != null && !now.trial && !open.contains(now.id)) hush(true); // somebody goes there, or it runs again
            if (now == null && !next.isEmpty()) ring(next.poll());
        });
    }

    // --- Ringing ------------------------------------------------------------------------------------------------------------

    private void ring(Job j) {
        now = j; awake.acquire(LASTS + 10_000); getSystemService(NotificationManager.class).notify(ALARM, alarm(j, true)); main.removeCallbacks(end); main.postDelayed(end, LASTS);
        AudioAttributes loud = new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM).setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build();
        try { silent(); player = MediaPlayer.create(this, R.raw.ring, loud, getSystemService(AudioManager.class).generateAudioSessionId()); player.setLooping(true); player.start(); } catch (RuntimeException e) { /* it still shakes and shows */ }
        Vibrator v = getSystemService(Vibrator.class); if (v != null) v.vibrate(VibrationEffect.createWaveform(new long[] {0, 500, 250, 500, 250, 700, 900}, 0), loud);
        Alarm.draw(); Main.tell("ringing", null);
    }
    private void silent() { if (player != null) { try { player.stop(); } catch (RuntimeException e) { /* it had not begun */ } player.release(); player = null; } }
    private void silence() { silent(); Vibrator v = getSystemService(Vibrator.class); if (v != null) v.cancel(); main.removeCallbacks(end); if (awake.isHeld()) awake.release(); getSystemService(NotificationManager.class).cancel(ALARM); }
    /** Quiet. What nobody answered stays to be read, without a sound. */
    void hush(boolean answered) {
        Job was = now; silence(); now = null; if (was != null && !answered) getSystemService(NotificationManager.class).notify(ALARM, alarm(was, false));
        if (!next.isEmpty()) ring(next.poll()); else { Alarm.draw(); if (!Where.rings(this)) stopSelf(); }
    }

    // --- What stands on the screen --------------------------------------------------------------------------------------------

    private void stand() { if (Build.VERSION.SDK_INT >= 29) startForeground(STANDING, standing(), ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE); else startForeground(STANDING, standing()); }
    private Notification standing() {
        int says = state.equals("away") ? R.string.s_away : state.equals("out") ? R.string.s_signed_out : R.string.s_watching;
        return new Notification.Builder(this, "standing").setSmallIcon(R.drawable.small).setColor(0xfff4a862).setContentTitle("NEXORA").setContentText(Where.word(this, says)).setOngoing(true).setShowWhen(false).setCategory(Notification.CATEGORY_SERVICE)
            .setContentIntent(PendingIntent.getActivity(this, 0, new Intent(this, Main.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT)).build();
    }
    private Notification alarm(Job j, boolean loud) {
        PendingIntent open = PendingIntent.getActivity(this, 1, new Intent(this, Alarm.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_NO_USER_ACTION), PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        PendingIntent page = PendingIntent.getActivity(this, 4, new Intent(this, Main.class).putExtra("page", "/machines/" + j.machine).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        Notification.Builder b = new Notification.Builder(this, loud ? "alarm" : "standing").setSmallIcon(R.drawable.small).setColor(0xfff0786a).setContentTitle(j.name + ": " + Where.word(this, R.string.stands)).setContentText(j.trial ? Where.word(this, R.string.trial) : j.place.isEmpty() ? j.title : j.title + " · " + j.place)
            .setCategory(Notification.CATEGORY_ALARM).setVisibility(Notification.VISIBILITY_PUBLIC).setWhen(j.at).setShowWhen(true).setUsesChronometer(loud).setContentIntent(loud || j.trial ? open : page).setAutoCancel(!loud);
        if (loud) b.setOngoing(true).setFullScreenIntent(open, true)
            .addAction(new Notification.Action.Builder(null, Where.word(this, R.string.going), PendingIntent.getActivity(this, 2, new Intent(this, Alarm.class).setAction("go").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT)).build())
            .addAction(new Notification.Action.Builder(null, Where.word(this, R.string.quiet), PendingIntent.getForegroundService(this, 3, new Intent(this, Ring.class).setAction(QUIET), PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT)).build());
        return b.build();
    }
}
