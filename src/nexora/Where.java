package nexora;

import android.content.Context;
import android.content.SharedPreferences;
import android.content.res.Configuration;
import java.util.Locale;

/** Where this phone works: by itself, or with the factory's computer. The few things the app has to remember. */
final class Where {
    private Where() {}

    static SharedPreferences kept(Context c) { return c.getSharedPreferences("where", Context.MODE_PRIVATE); }
    /** "" until somebody has chosen, "here" on this phone alone, "computer" with the one in the factory. */
    static String mode(Context c) { return kept(c).getString("mode", ""); }
    static boolean far(Context c) { return "computer".equals(mode(c)); }
    /** The computer's address, such as https://192.168.1.20:8443, and the print of the key it proves itself with. */
    static String at(Context c) { return kept(c).getString("at", ""); }
    static String print(Context c) { return kept(c).getString("print", ""); }
    static boolean rings(Context c) { return far(c) && kept(c).getBoolean("ring", false); }

    /** The app speaks the language that is chosen in it, whatever the phone itself speaks. */
    static Context spoken(Context c) {
        String lang = kept(c).getString("lang", "");
        if (lang.isEmpty()) return c;
        Configuration of = new Configuration(c.getResources().getConfiguration());
        of.setLocale(new Locale(lang));
        return c.createConfigurationContext(of);
    }
    static String word(Context c, int id, Object... with) { return spoken(c).getString(id, with); }
    static boolean arabic(Context c) { return spoken(c).getResources().getConfiguration().getLayoutDirection() == android.view.View.LAYOUT_DIRECTION_RTL; }
}
