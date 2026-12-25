package android.app.job;

public class JobInfo {
    public boolean periodic, user;
    public boolean isPeriodic() { return periodic; }
    public boolean isUserInitiated() { return user; }
}
