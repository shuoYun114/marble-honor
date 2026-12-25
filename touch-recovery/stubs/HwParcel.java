package android.os;
import java.util.ArrayList;
public class HwParcel {
    public static int live;
    public int status;
    public boolean released, verified, temporaryReleased;
    public String token;
    public final ArrayList<Integer> values = new ArrayList<>();
    public HwParcel() { live++; }
    public void writeInterfaceToken(String value) { token = value; }
    public void writeInt32(int value) { values.add(value); }
    public void verifySuccess() { verified = true; }
    public int readInt32() {
        if (!verified) throw new AssertionError();
        return status;
    }
    public void releaseTemporaryStorage() { temporaryReleased = true; }
    public void release() {
        if (released || token != null && !temporaryReleased) throw new AssertionError();
        live--;
        released = true;
    }
}
