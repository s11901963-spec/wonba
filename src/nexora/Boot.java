package nexora;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** The phone was switched on, or the app was renewed: it goes on ringing without being opened. */
public final class Boot extends BroadcastReceiver {
    @Override public void onReceive(Context c, Intent i) { if (Where.rings(c)) Ring.tell(c, Ring.RUN); }
}
