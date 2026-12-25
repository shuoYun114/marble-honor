package hihonor.android.security.facerecognition;
public class FaceRecognizeManagerImpl {
    public interface FaceRecognizeCallback { void onCallbackEvent(int id, int type, int code, int result); }
    public static final class FaceInfo { public int faceId; public String name; }
    public static final class FaceRecognitionAbility {
        public int faceMode;
        public boolean isFaceRecognitionSupport;
        public int reserve;
        public int secureLevel;
    }
}
