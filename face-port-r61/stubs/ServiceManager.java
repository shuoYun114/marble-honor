package android.os;
public class ServiceManager {
    public static final class Endpoint implements IBinder {
        public boolean alive = true;
        public boolean isBinderAlive() { return alive; }
    }
    public static Endpoint face = new Endpoint();
    public static IBinder checkService(String key) {
        assert key.equals("face");
        return face;
    }
}
