package nexora;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import android.webkit.MimeTypeMap;
import java.io.File;
import java.io.FileNotFoundException;

/** Hands one file at a time to the app that a person has chosen for it, and takes the picture that the phone's camera made. */
public final class Files extends ContentProvider {
    static final String AT = "io.github.s11901963_spec.nexora.files";

    static File folder(Context c) { File f = new File(c.getCacheDir(), "given"); f.mkdirs(); return f; }
    static Uri uri(File f) { return new Uri.Builder().scheme("content").authority(AT).appendPath(f.getParentFile().getName()).appendPath(f.getName()).build(); }
    /** A place for one file; what lies here for more than a day is thrown away. */
    static File fresh(Context c, String name) {
        File[] old = folder(c).listFiles(); if (old != null) for (File d : old) if (System.currentTimeMillis() - d.lastModified() > 86_400_000L) { File[] in = d.listFiles(); if (in != null) for (File f : in) f.delete(); d.delete(); }
        File d = new File(folder(c), Long.toString(System.nanoTime(), 36)); d.mkdirs(); return new File(d, name.replaceAll("[/\\\\\\x00-\\x1f:*?\"<>|]+", " ").trim());
    }

    private File file(Uri u) throws FileNotFoundException {
        if (u.getPathSegments().size() != 2) throw new FileNotFoundException(); File f = new File(new File(folder(getContext()), u.getPathSegments().get(0)), u.getPathSegments().get(1));
        try { if (!f.getCanonicalPath().startsWith(folder(getContext()).getCanonicalPath() + File.separator)) throw new FileNotFoundException(); } catch (java.io.IOException e) { throw new FileNotFoundException(); } return f;
    }
    static String type(String name) { int i = name.lastIndexOf('.'); String t = i < 0 ? null : MimeTypeMap.getSingleton().getMimeTypeFromExtension(name.substring(i + 1).toLowerCase(java.util.Locale.ROOT)); return t == null ? "application/octet-stream" : t; }

    @Override public boolean onCreate() { return true; }
    @Override public String getType(Uri u) { return type(String.valueOf(u.getLastPathSegment())); }
    @Override public ParcelFileDescriptor openFile(Uri u, String mode) throws FileNotFoundException { return ParcelFileDescriptor.open(file(u), ParcelFileDescriptor.parseMode(mode)); }
    @Override public Cursor query(Uri u, String[] want, String where, String[] with, String order) {
        try { File f = file(u); String[] of = want == null ? new String[] {OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE} : want; Object[] row = new Object[of.length];
            for (int i = 0; i < of.length; i++) row[i] = OpenableColumns.DISPLAY_NAME.equals(of[i]) ? f.getName() : OpenableColumns.SIZE.equals(of[i]) ? (Object) f.length() : null;
            MatrixCursor c = new MatrixCursor(of, 1); c.addRow(row); return c; } catch (FileNotFoundException e) { return null; }
    }
    @Override public Uri insert(Uri u, ContentValues v) { return null; }
    @Override public int delete(Uri u, String s, String[] a) { return 0; }
    @Override public int update(Uri u, ContentValues v, String s, String[] a) { return 0; }
}
