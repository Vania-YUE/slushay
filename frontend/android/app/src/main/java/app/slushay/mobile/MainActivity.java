package app.slushay.mobile;

import android.content.Intent;
import android.os.Bundle;
import android.webkit.JavascriptInterface;
import android.webkit.WebSettings;
import android.webkit.WebView;
import androidx.activity.EdgeToEdge;
import com.getcapacitor.BridgeActivity;
import org.json.JSONObject;

public class MainActivity extends BridgeActivity {
    private volatile String pendingShareText = null;

    private final class ShareBridge {
        @JavascriptInterface
        public String consumePendingShare() {
            String value = pendingShareText;
            pendingShareText = null;
            return value != null ? value : "";
        }
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        EdgeToEdge.enable(this);
        configureWebView();
        captureShareIntent(getIntent(), false);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        captureShareIntent(intent, true);
    }

    private void configureWebView() {
        if (this.bridge == null) return;
        WebView webView = this.bridge.getWebView();
        if (webView == null) return;
        WebSettings settings = webView.getSettings();
        // Allow seamless audio/video switching and sentence-loop resume without gesture blocks
        settings.setMediaPlaybackRequiresUserGesture(false);
        webView.addJavascriptInterface(new ShareBridge(), "SlushayAndroid");
    }

    private void captureShareIntent(Intent intent, boolean dispatchImmediately) {
        if (intent == null) return;
        String action = intent.getAction();
        String type = intent.getType();
        if (!Intent.ACTION_SEND.equals(action) || type == null || !type.startsWith("text/")) {
            return;
        }
        String text = intent.getStringExtra(Intent.EXTRA_TEXT);
        String subject = intent.getStringExtra(Intent.EXTRA_SUBJECT);
        String combined = text != null ? text.trim() : "";
        if (combined.isEmpty() && subject != null) {
            combined = subject.trim();
        } else if (!combined.isEmpty() && subject != null && !subject.trim().isEmpty() && !combined.contains(subject.trim())) {
            combined = subject.trim() + " " + combined;
        }
        if (combined.isEmpty()) return;

        pendingShareText = combined;
        if (dispatchImmediately && this.bridge != null && this.bridge.getWebView() != null) {
            final String quoted = JSONObject.quote(combined);
            final WebView webView = this.bridge.getWebView();
            webView.post(() -> {
                String js = "window.__SLUSHAY_PENDING_SHARE__ = " + quoted + ";"
                    + "window.dispatchEvent(new CustomEvent('slushay:share', { detail: { text: " + quoted + " } }));";
                webView.evaluateJavascript(js, null);
            });
        }
    }
}
