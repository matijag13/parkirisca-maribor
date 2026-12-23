package si.parkiranjemb.app

import android.app.NotificationChannel
import android.app.NotificationManager
import android.os.Build
import android.os.Bundle
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "parkiranje/easypark").setMethodCallHandler { klic, odgovor ->
            if (klic.method != "odpri") return@setMethodCallHandler odgovor.notImplemented()
            val namera = packageManager.getLaunchIntentForPackage("net.easypark.android")
            if (namera != null) startActivity(namera)
            odgovor.success(namera != null)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            // kanal, ki ga v obvestilu navede strežnik (obvestila.py)
            getSystemService(NotificationManager::class.java).createNotificationChannel(
                NotificationChannel("parkiranje", "Parkiranje", NotificationManager.IMPORTANCE_HIGH)
            )
        }
    }
}
