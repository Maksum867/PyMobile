package org.pymobile.app.services;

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
import java.io.FileInputStream;
import java.io.FileNotFoundException;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.List;
import java.util.Locale;

/**
 * Pure-framework {@link ContentProvider} exposing files under the app's private
 * {@code cache/} and {@code files/} roots via {@code content://} URIs without
 * requiring an AndroidX dependency.
 *
 * <p>Prevents {@code FileUriExposedException} on Android 7+ (API 24+) when
 * handing output paths to camera capture intents or sharing files with other
 * apps. Every resolved path is canonicalised and constrained to its root to
 * reject {@code ..} traversal.
 */
public final class PyMobileFileProvider extends ContentProvider {
    private static final String AUTHORITY_SUFFIX = ".pymobile.fileprovider";
    private static final String[] DEFAULT_COLUMNS = {
        OpenableColumns.DISPLAY_NAME,
        OpenableColumns.SIZE,
    };

    public static String authority(Context ctx) {
        return ctx.getPackageName() + AUTHORITY_SUFFIX;
    }

    /**
     * Build a {@code content://} URI for {@code file}. If {@code file} lives
     * inside {@code getCacheDir()} or {@code getFilesDir()}, it is mapped
     * directly; otherwise an {@link IllegalArgumentException} is thrown.
     */
    public static Uri uriForFile(Context ctx, File file) throws IOException {
        File canonical = file.getCanonicalFile();
        File cacheRoot = ctx.getCacheDir().getCanonicalFile();
        String relCache = relativePath(cacheRoot, canonical);
        if (relCache != null) {
            return buildUri(ctx, "cache", relCache);
        }
        File filesRoot = ctx.getFilesDir().getCanonicalFile();
        String relFiles = relativePath(filesRoot, canonical);
        if (relFiles != null) {
            return buildUri(ctx, "files", relFiles);
        }
        throw new IllegalArgumentException(
            "File is outside app cache/files directories: " + canonical.getPath()
        );
    }

    /**
     * Return a {@code content://} URI for sharing {@code source}, copying it
     * into {@code cache/shared/} first if it resides outside app-private roots.
     */
    public static Uri shareableUri(Context ctx, File source) throws IOException {
        File canonical = source.getCanonicalFile();
        if (relativePath(ctx.getCacheDir().getCanonicalFile(), canonical) != null
            || relativePath(ctx.getFilesDir().getCanonicalFile(), canonical) != null) {
            return uriForFile(ctx, canonical);
        }
        File sharedDir = new File(ctx.getCacheDir(), "shared");
        if (!sharedDir.isDirectory() && !sharedDir.mkdirs()) {
            throw new IOException("Could not create shared cache directory");
        }
        String safeName = source.getName();
        if (safeName == null || safeName.isEmpty() || safeName.contains("/") || safeName.contains("\\")) {
            safeName = "shared-" + System.currentTimeMillis();
        }
        File staged = new File(sharedDir, safeName);
        copyFile(canonical, staged);
        return uriForFile(ctx, staged);
    }

    static String guessMimeType(File file, String explicitMime) {
        if (explicitMime != null && !explicitMime.trim().isEmpty()) {
            return explicitMime.trim();
        }
        String name = file.getName();
        int dot = name.lastIndexOf('.');
        if (dot >= 0 && dot < name.length() - 1) {
            String ext = name.substring(dot + 1).toLowerCase(Locale.ROOT);
            String detected = MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext);
            if (detected != null && !detected.isEmpty()) {
                return detected;
            }
        }
        return "application/octet-stream";
    }

    static void copyFile(File src, File dst) throws IOException {
        File parent = dst.getParentFile();
        if (parent != null && !parent.isDirectory() && !parent.mkdirs()) {
            throw new IOException("Could not create directory: " + parent.getPath());
        }
        try (InputStream in = new FileInputStream(src);
             OutputStream out = new FileOutputStream(dst)) {
            byte[] buf = new byte[16384];
            int n;
            while ((n = in.read(buf)) >= 0) {
                if (n > 0) {
                    out.write(buf, 0, n);
                }
            }
            out.flush();
        }
    }

    private static Uri buildUri(Context ctx, String tag, String relative) {
        Uri.Builder builder = new Uri.Builder()
            .scheme("content")
            .authority(authority(ctx))
            .appendPath(tag);
        for (String segment : relative.split("/")) {
            if (!segment.isEmpty()) {
                builder.appendPath(segment);
            }
        }
        return builder.build();
    }

    private static String relativePath(File root, File target) {
        String rootPath = root.getPath();
        String targetPath = target.getPath();
        if (targetPath.equals(rootPath)) {
            return "";
        }
        String prefix = rootPath.endsWith(File.separator) ? rootPath : rootPath + File.separator;
        if (!targetPath.startsWith(prefix)) {
            return null;
        }
        return targetPath.substring(prefix.length()).replace(File.separatorChar, '/');
    }

    private File resolveUri(Uri uri) throws FileNotFoundException {
        Context ctx = getContext();
        if (ctx == null || uri == null) {
            throw new FileNotFoundException("Provider context or URI is null");
        }
        List<String> segments = uri.getPathSegments();
        if (segments == null || segments.size() < 2) {
            throw new FileNotFoundException("Invalid file URI: " + uri);
        }
        String rootTag = segments.get(0);
        File root;
        if ("cache".equals(rootTag)) {
            root = ctx.getCacheDir();
        } else if ("files".equals(rootTag)) {
            root = ctx.getFilesDir();
        } else {
            throw new FileNotFoundException("Unknown storage root: " + rootTag);
        }
        File current = root;
        for (int i = 1; i < segments.size(); i++) {
            String seg = segments.get(i);
            if (seg == null || seg.isEmpty() || ".".equals(seg) || "..".equals(seg)
                || seg.contains("/") || seg.contains("\\")) {
                throw new SecurityException("Invalid path segment in URI: " + uri);
            }
            current = new File(current, seg);
        }
        try {
            File canonicalRoot = root.getCanonicalFile();
            File canonicalTarget = current.getCanonicalFile();
            if (relativePath(canonicalRoot, canonicalTarget) == null) {
                throw new SecurityException("Resolved path escapes provider root");
            }
            return canonicalTarget;
        } catch (IOException err) {
            throw new FileNotFoundException("Could not resolve URI: " + err.getMessage());
        }
    }

    @Override
    public boolean onCreate() {
        return true;
    }

    @Override
    public Cursor query(
        Uri uri,
        String[] projection,
        String selection,
        String[] selectionArgs,
        String sortOrder
    ) {
        File file;
        try {
            file = resolveUri(uri);
        } catch (FileNotFoundException err) {
            return new MatrixCursor(projection == null ? DEFAULT_COLUMNS : projection, 0);
        }
        String[] cols = projection == null ? DEFAULT_COLUMNS : projection;
        String[] outCols = new String[cols.length];
        Object[] values = new Object[cols.length];
        int count = 0;
        for (String col : cols) {
            if (OpenableColumns.DISPLAY_NAME.equals(col)) {
                outCols[count] = OpenableColumns.DISPLAY_NAME;
                values[count] = file.getName();
                count++;
            } else if (OpenableColumns.SIZE.equals(col)) {
                outCols[count] = OpenableColumns.SIZE;
                values[count] = file.length();
                count++;
            }
        }
        String[] trimmedCols = new String[count];
        Object[] trimmedVals = new Object[count];
        System.arraycopy(outCols, 0, trimmedCols, 0, count);
        System.arraycopy(values, 0, trimmedVals, 0, count);
        MatrixCursor cursor = new MatrixCursor(trimmedCols, 1);
        cursor.addRow(trimmedVals);
        return cursor;
    }

    @Override
    public String getType(Uri uri) {
        try {
            return guessMimeType(resolveUri(uri), null);
        } catch (FileNotFoundException err) {
            return "application/octet-stream";
        }
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) {
        throw new UnsupportedOperationException("External inserts are not supported");
    }

    @Override
    public int delete(Uri uri, String selection, String[] selectionArgs) {
        try {
            File file = resolveUri(uri);
            return file.delete() ? 1 : 0;
        } catch (FileNotFoundException err) {
            return 0;
        }
    }

    @Override
    public int update(Uri uri, ContentValues values, String selection, String[] selectionArgs) {
        throw new UnsupportedOperationException("External updates are not supported");
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        File file = resolveUri(uri);
        int fileMode = modeToMode(mode);
        if ((fileMode & ParcelFileDescriptor.MODE_CREATE) != 0) {
            File parent = file.getParentFile();
            if (parent != null && !parent.isDirectory()) {
                parent.mkdirs();
            }
        }
        return ParcelFileDescriptor.open(file, fileMode);
    }

    private static int modeToMode(String mode) {
        if (mode == null || "r".equals(mode)) {
            return ParcelFileDescriptor.MODE_READ_ONLY;
        }
        if ("w".equals(mode) || "wt".equals(mode)) {
            return ParcelFileDescriptor.MODE_WRITE_ONLY
                | ParcelFileDescriptor.MODE_CREATE
                | ParcelFileDescriptor.MODE_TRUNCATE;
        }
        if ("wa".equals(mode)) {
            return ParcelFileDescriptor.MODE_WRITE_ONLY
                | ParcelFileDescriptor.MODE_CREATE
                | ParcelFileDescriptor.MODE_APPEND;
        }
        if ("rw".equals(mode)) {
            return ParcelFileDescriptor.MODE_READ_WRITE | ParcelFileDescriptor.MODE_CREATE;
        }
        if ("rwt".equals(mode)) {
            return ParcelFileDescriptor.MODE_READ_WRITE
                | ParcelFileDescriptor.MODE_CREATE
                | ParcelFileDescriptor.MODE_TRUNCATE;
        }
        throw new IllegalArgumentException("Unsupported openFile mode: " + mode);
    }
}
