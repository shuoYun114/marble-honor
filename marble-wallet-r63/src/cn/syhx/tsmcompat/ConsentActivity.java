package cn.syhx.tsmcompat;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.graphics.Typeface;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;
import java.io.File;

/** Author: 烁云辉霞. Displays the original caller's declaration and returns only a human choice. */
public final class ConsentActivity extends Activity {
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        setResult(RESULT_CANCELED);
        try {
            if (!"com.miui.tsmclient".equals(getCallingPackage())
                    || !PinnedApk.matches(new File(getPackageManager()
                            .getApplicationInfo("com.miui.tsmclient", 0).sourceDir))) {
                finish();
                return;
            }
        } catch (Exception invalidCaller) {
            finish();
            return;
        }
        setTitle("智能卡使用确认");
        Intent declaration = getIntent();
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setFitsSystemWindows(true);
        root.setPadding(dp(24), dp(16), dp(24), dp(16));

        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        LinearLayout content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        scroll.addView(content);
        root.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));

        TextView title = text("使用智能卡前，请阅读", 22);
        title.setTypeface(null, Typeface.BOLD);
        content.addView(title);
        TextView purpose = text(declaration.getStringExtra("all_purpose"), 16);
        purpose.setPadding(0, dp(16), 0, dp(8));
        content.addView(purpose);
        addDescriptions(content, declaration.getStringArrayExtra("runtime_perm_desc"));
        addDescriptions(content, declaration.getStringArrayExtra("optional_perm_desc"));
        content.addView(text("系统权限由 Android 单独管理，请按后续系统提示选择。", 14));

        String privacy = declaration.getStringExtra("privacy_policy");
        String agreement = declaration.getStringExtra("user_agreement");
        addLink(content, "查看智能卡隐私政策", privacy);
        addLink(content, "查看智能卡用户协议", agreement);
        TextView owner = text("兼容组件作者：烁云辉霞", 14);
        owner.setPadding(0, dp(16), 0, dp(16));
        content.addView(owner);

        LinearLayout actions = new LinearLayout(this);
        actions.setPadding(0, dp(16), 0, 0);
        Button decline = button("不同意并退出");
        decline.setOnClickListener(view -> finish());
        Button accept = button("阅读并同意");
        accept.setEnabled(validLink(privacy) && validLink(agreement));
        accept.setOnClickListener(view -> {
            setResult(1); // The original TSM privacy fragment defines 1 as the user's acceptance.
            finish();
        });
        LinearLayout.LayoutParams left = new LinearLayout.LayoutParams(0, -2, 1);
        left.setMargins(0, 0, dp(8), 0);
        actions.addView(decline, left);
        actions.addView(accept, new LinearLayout.LayoutParams(0, -2, 1));
        root.addView(actions);
        if (!accept.isEnabled()) content.addView(text("应用未提供有效的协议链接，暂无法继续。", 16));
        setContentView(root);
    }

    private void addDescriptions(LinearLayout parent, String[] descriptions) {
        if (descriptions == null) return;
        for (String description : descriptions) {
            if (description != null && !description.isEmpty()) {
                TextView item = text(description, 16);
                item.setPadding(0, dp(8), 0, dp(8));
                parent.addView(item);
            }
        }
    }

    private void addLink(LinearLayout parent, String title, String url) {
        Button link = button(title);
        link.setEnabled(validLink(url));
        link.setOnClickListener(view -> {
            try { startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url))); }
            catch (android.content.ActivityNotFoundException unavailable) {
                Toast.makeText(this, "当前没有可打开链接的浏览器", Toast.LENGTH_LONG).show();
            }
        });
        parent.addView(link, new LinearLayout.LayoutParams(-1, -2));
    }

    private boolean validLink(String value) {
        if (value == null) return false;
        Uri uri = Uri.parse(value);
        String host = uri.getHost();
        return "https".equals(uri.getScheme()) && host != null
                && (host.equals("mi.com") || host.endsWith(".mi.com")
                || host.equals("miui.com") || host.endsWith(".miui.com")
                || host.equals("xiaomi.com") || host.endsWith(".xiaomi.com"));
    }

    private TextView text(String value, int size) {
        TextView text = new TextView(this);
        text.setText(value == null ? "" : value);
        text.setTextSize(size);
        text.setLineSpacing(0, 1.4f);
        text.setTextIsSelectable(true);
        return text;
    }

    private Button button(String title) {
        Button button = new Button(this);
        button.setText(title);
        button.setTextSize(16);
        button.setAllCaps(false);
        button.setMinHeight(dp(48));
        return button;
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }
}
