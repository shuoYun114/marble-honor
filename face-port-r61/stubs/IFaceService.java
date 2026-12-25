package android.hardware.face;
import android.os.IBinder;
import android.os.RemoteException;
import java.util.List;

public interface IFaceService {
    int getLockoutModeForUser(int sensorId, int userId) throws RemoteException;
    List<Face> getEnrolledFaces(int sensorId, int userId, String pkg) throws RemoteException;
    class Stub {
        public static IFaceService asInterface(IBinder binder) {
            if (binder == null) return null;
            return new IFaceService() {
                private void check(int sensor, int user) throws RemoteException {
                    assert sensor == 8 && user == 0;
                    if (!binder.isBinderAlive() || FaceManager.interrupted) throw new RemoteException();
                }
                public int getLockoutModeForUser(int sensor, int user) throws RemoteException {
                    check(sensor, user);
                    return FaceManager.lockout;
                }
                public List<Face> getEnrolledFaces(int sensor, int user, String pkg) throws RemoteException {
                    check(sensor, user);
                    assert pkg.equals(android.app.ActivityThread.pkg);
                    return List.copyOf(FaceManager.faces);
                }
            };
        }
    }
}
