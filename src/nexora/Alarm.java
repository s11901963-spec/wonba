package nexora;

import android.app.Activity;
import android.app.KeyguardManager;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import io.github.s11901963_spec.nexora.R;
import java.util.Locale;

/** What the phone shows when it rings, over the lock as well: which machine, what is wrong, what helped before, and two buttons for a thumb in a glove. */
public final class Alarm extends Activity {
    private static final int PAGE = 0xff0a2126, PANEL = 0xff102d33, RAISED = 0xff193d44, INK = 0xfff5f2e8, MUTED = 0xffbacccb, ACCENT = 0xfff4a862, DARK = 0xff2b1605, BAD = 0xfff0786a, GOOD = 0xff7fdcc4;
    private static Alarm shown;
    private final Handler main = new Handler(Looper.getMainLooper()); private TextView time; private Ring.Job job; private boolean busy; private Typeface plain, strong;

    /** Shows what rings now, or goes away when nothing does. */
    static void draw() { Alarm a = shown; if (a != null) a.main.post(a::show); }

    @Override protected void onCreate(Bundle kept) {
        super.onCreate(kept); shown = this; getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON | WindowManager.LayoutParams.FLAG_ALLOW_LOCK_WHILE_SCREEN_ON);
        if (Build.VERSION.SDK_INT >= 27) { setShowWhenLocked(true); setTurnScreenOn(true); } else getWindow().addFlags(WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED | WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON);
        plain = getResources().getFont(R.font.readex); strong = getResources().getFont(R.font.readex_strong); show(); asked(getIntent());
    }
    @Override protected void onNewIntent(Intent i) { super.onNewIntent(i); setIntent(i); show(); asked(i); }
    private void asked(Intent i) { if (i != null && "go".equals(i.getAction())) { i.setAction(null); go(); } }
    @Override protected void onDestroy() { if (shown == this) shown = null; main.removeCallbacksAndMessages(null); super.onDestroy(); }

    private int px(float dp) { return Math.round(dp * getResources().getDisplayMetrics().density); }
    private TextView text(String s, float size, int color, boolean bold) { TextView t = new TextView(this); t.setText(s); t.setTextSize(size); t.setTextColor(color); t.setTypeface(bold ? strong : plain); t.setTextDirection(View.TEXT_DIRECTION_LOCALE); return t; }
    private GradientDrawable box(int fill, float round, int line) { GradientDrawable d = new GradientDrawable(); d.setColor(fill); d.setCornerRadius(px(round)); if (line != 0) d.setStroke(px(2.5f), line); return d; }
    private LinearLayout.LayoutParams wide(int top) { LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(-1, -2); p.topMargin = px(top); return p; }
    private Button button(String s, int fill, int ink, View.OnClickListener then) { Button b = new Button(this); b.setText(s); b.setAllCaps(false); b.setTextSize(22); b.setTypeface(strong); b.setTextColor(ink); b.setBackground(box(fill, 18, 0)); b.setStateListAnimator(null); b.setMinHeight(px(76)); b.setOnClickListener(then); return b; }

    private void show() {
        if (busy) return; Ring.Job j = Ring.now; if (j == null) { finish(); return; } job = j;
        LinearLayout all = new LinearLayout(this); all.setOrientation(LinearLayout.VERTICAL); all.setBackgroundColor(PAGE); all.setLayoutDirection(Where.arabic(this) ? View.LAYOUT_DIRECTION_RTL : View.LAYOUT_DIRECTION_LTR);
        LinearLayout in = new LinearLayout(this); in.setOrientation(LinearLayout.VERTICAL); in.setGravity(Gravity.CENTER_HORIZONTAL); in.setPadding(px(24), px(22), px(24), px(12));
        TextView no = text(j.number, 68, INK, true); no.setGravity(Gravity.CENTER); no.setBackground(box(0xff081a1e, 30, BAD)); no.setIncludeFontPadding(false); in.addView(no, new LinearLayout.LayoutParams(px(148), px(148)));
        TextView name = text(j.name, 36, INK, true); name.setGravity(Gravity.CENTER); in.addView(name, wide(18));
        TextView what = text(j.place.isEmpty() ? j.title : j.title + " · " + j.place, 21, MUTED, false); what.setGravity(Gravity.CENTER); in.addView(what, wide(2));
        time = text("", 46, BAD, true); time.setGravity(Gravity.CENTER); time.setTextDirection(View.TEXT_DIRECTION_LTR); in.addView(time, wide(12));
        if (!j.helps.isEmpty()) { TextView h = text(Where.word(this, R.string.helped) + ": " + j.helps, 19, INK, false); h.setBackground(box(0xff15423b, 16, 0)); h.setPadding(px(18), px(14), px(18), px(14)); in.addView(h, wide(16)); }
        if (j.trial) { TextView h = text(Where.word(this, R.string.trial), 19, INK, false); h.setGravity(Gravity.CENTER); h.setBackground(box(PANEL, 16, 0)); h.setPadding(px(18), px(14), px(18), px(14)); in.addView(h, wide(16)); }
        ScrollView s = new ScrollView(this); s.setFillViewport(true); in.setGravity(Gravity.CENTER); s.addView(in); all.addView(s, new LinearLayout.LayoutParams(-1, 0, 1));
        LinearLayout acts = new LinearLayout(this); acts.setOrientation(LinearLayout.VERTICAL); acts.setPadding(px(18), px(8), px(18), px(18));
        acts.addView(button(Where.word(this, R.string.going), ACCENT, DARK, v -> go()), wide(0)); acts.addView(button(Where.word(this, R.string.quiet), RAISED, INK, v -> { Ring.tell(this, Ring.QUIET); finish(); }), wide(12)); all.addView(acts);
        all.setOnApplyWindowInsetsListener((v, i) -> { v.setPadding(i.getSystemWindowInsetLeft(), i.getSystemWindowInsetTop(), i.getSystemWindowInsetRight(), i.getSystemWindowInsetBottom()); return i; });
        setContentView(all); main.removeCallbacks(tick); tick.run();
    }
    private final Runnable tick = new Runnable() { @Override public void run() { long s = Math.max(0, (System.currentTimeMillis() - job.at) / 1000); time.setText(s < 3600 ? String.format(Locale.ROOT, "%d:%02d", s / 60, s % 60) : String.format(Locale.ROOT, "%d:%02d:%02d", s / 3600, s / 60 % 60, s % 60)); main.postDelayed(this, 1000); } };

    /** “I am going there”: said to the factory's computer first, and quiet only when it has arrived. */
    private void go() {
        Ring.Job j = Ring.now; if (j == null || busy) return; if (j.trial) { Ring.tell(this, Ring.QUIET); finish(); return; } busy = true;
        new Thread(() -> {
            boolean ok; try { Door.ask(this, "POST", "/api/v1/upkeep/jobs/" + j.id + "/take", "{}", 9000); ok = true; } catch (java.io.IOException e) { ok = false; } boolean well = ok;
            main.post(() -> { busy = false; android.widget.Toast.makeText(this, Where.word(this, well ? R.string.sent : R.string.not_sent), android.widget.Toast.LENGTH_LONG).show(); if (!well) return;
                Ring.tell(this, Ring.QUIET); Intent page = new Intent(this, Main.class).putExtra("page", "/machines/" + j.machine).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK); KeyguardManager lock = getSystemService(KeyguardManager.class);
                if (lock.isKeyguardLocked()) lock.requestDismissKeyguard(this, new KeyguardManager.KeyguardDismissCallback() { @Override public void onDismissSucceeded() { startActivity(page); finish(); } @Override public void onDismissCancelled() { finish(); } @Override public void onDismissError() { finish(); } }); else { startActivity(page); finish(); } });
        }, "take").start();
    }
}
