package android.content;

public class Context {
    public ContentResolver getContentResolver() { return new ContentResolver(); }
    public <T> T getSystemService(Class<T> type) {
        return type.cast(new android.os.PowerManager());
    }
}
