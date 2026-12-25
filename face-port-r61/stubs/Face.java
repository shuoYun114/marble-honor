package android.hardware.face;
public class Face {
    private final int id;
    public Face(int id) { this.id = id; }
    public int getBiometricId() { return id; }
    public CharSequence getName() { return "test"; }
}
