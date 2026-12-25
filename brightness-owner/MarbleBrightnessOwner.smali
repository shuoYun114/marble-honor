.class final Lcom/android/server/lights/MarbleBrightnessOwner;
.super Ljava/lang/Object;

# 每次实际切换用户都新建一个对象。即使切回同一个 ID，旧消息仍持有旧对象。
.field final mCurrentUserId:I
.field volatile mInAutoBrightnessDimmingScene:Z
# LightsService 重新允许写库时，只重放本次登录收到的采样。
.field volatile sample:Ljava/lang/Float;
# 以下字段只有 HnBrightnessHandler 写入和读取。
.field mBrightnessLastFrame:F
.field mBrightnessFloatLastFrame:F
.field mBrightnessLastFrameNotSkip:F
.field hasFrame:Z

.method constructor <init>(I)V
    .registers 2
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    iput p1, p0, Lcom/android/server/lights/MarbleBrightnessOwner;->mCurrentUserId:I
    return-void
.end method
