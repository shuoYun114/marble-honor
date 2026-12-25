package de.robv.android.xposed;

import android.content.SharedPreferences;
import android.util.Xml;

import org.xmlpull.v1.XmlPullParser;

import java.io.File;
import java.io.FileInputStream;
import java.io.InputStream;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;

/** Read-only XSharedPreferences compatibility shim for legacy Xposed modules. */
public class XSharedPreferences implements SharedPreferences {
    private final File mFile;
    private Map<String, Object> mMap = Collections.emptyMap();
    private long mLastModified;
    private long mFileSize;

    public XSharedPreferences(File prefFile) {
        mFile = prefFile;
        reload();
    }

    public XSharedPreferences(String packageName) {
        this(packageName, packageName + "_preferences");
    }

    public XSharedPreferences(String packageName, String prefFileName) {
        mFile = new File("/data/user/0/" + packageName + "/shared_prefs/" + prefFileName + ".xml");
        reload();
    }

    public File getFile() {
        return mFile;
    }

    public boolean makeWorldReadable() {
        return mFile != null && mFile.canRead();
    }

    public synchronized boolean hasFileChanged() {
        if (mFile == null || !mFile.canRead()) return false;
        return mFile.lastModified() != mLastModified || mFile.length() != mFileSize;
    }

    public synchronized void reload() {
        if (mFile == null || !mFile.canRead()) {
            mMap = Collections.emptyMap();
            return;
        }
        Map<String, Object> parsed = new HashMap<>();
        try (InputStream in = new FileInputStream(mFile)) {
            XmlPullParser parser = Xml.newPullParser();
            parser.setInput(in, "UTF-8");
            int event = parser.getEventType();
            String setName = null;
            Set<String> setValues = null;
            while (event != XmlPullParser.END_DOCUMENT) {
                if (event == XmlPullParser.START_TAG) {
                    String tag = parser.getName();
                    String name = parser.getAttributeValue(null, "name");
                    if ("string".equals(tag) && name != null) {
                        if (setValues != null) {
                            setValues.add(parser.nextText());
                        } else {
                            parsed.put(name, parser.nextText());
                        }
                    } else if ("string".equals(tag) && setValues != null) {
                        setValues.add(parser.nextText());
                    } else if ("boolean".equals(tag) && name != null) {
                        parsed.put(name, Boolean.parseBoolean(parser.getAttributeValue(null, "value")));
                    } else if ("int".equals(tag) && name != null) {
                        parsed.put(name, Integer.parseInt(parser.getAttributeValue(null, "value")));
                    } else if ("long".equals(tag) && name != null) {
                        parsed.put(name, Long.parseLong(parser.getAttributeValue(null, "value")));
                    } else if ("float".equals(tag) && name != null) {
                        parsed.put(name, Float.parseFloat(parser.getAttributeValue(null, "value")));
                    } else if ("set".equals(tag) && name != null) {
                        setName = name;
                        setValues = new HashSet<>();
                    }
                } else if (event == XmlPullParser.END_TAG && "set".equals(parser.getName()) && setName != null) {
                    parsed.put(setName, setValues);
                    setName = null;
                    setValues = null;
                }
                event = parser.next();
            }
            mLastModified = mFile.lastModified();
            mFileSize = mFile.length();
            mMap = parsed;
        } catch (Throwable ignored) {
            mMap = Collections.emptyMap();
        }
    }

    @Override public Map<String, ?> getAll() { return new HashMap<>(mMap); }
    @Override public String getString(String key, String defValue) {
        Object v = mMap.get(key);
        return v instanceof String ? (String) v : defValue;
    }
    @SuppressWarnings("unchecked")
    @Override public Set<String> getStringSet(String key, Set<String> defValues) {
        Object v = mMap.get(key);
        return v instanceof Set ? (Set<String>) v : defValues;
    }
    @Override public int getInt(String key, int defValue) {
        Object v = mMap.get(key);
        return v instanceof Integer ? (Integer) v : defValue;
    }
    @Override public long getLong(String key, long defValue) {
        Object v = mMap.get(key);
        return v instanceof Long ? (Long) v : defValue;
    }
    @Override public float getFloat(String key, float defValue) {
        Object v = mMap.get(key);
        return v instanceof Float ? (Float) v : defValue;
    }
    @Override public boolean getBoolean(String key, boolean defValue) {
        Object v = mMap.get(key);
        return v instanceof Boolean ? (Boolean) v : defValue;
    }
    @Override public boolean contains(String key) { return mMap.containsKey(key); }
    @Override public Editor edit() { throw new UnsupportedOperationException("read-only"); }
    @Override public void registerOnSharedPreferenceChangeListener(OnSharedPreferenceChangeListener listener) {}
    @Override public void unregisterOnSharedPreferenceChangeListener(OnSharedPreferenceChangeListener listener) {}
}
