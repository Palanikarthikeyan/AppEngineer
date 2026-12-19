package com.example.fieldtracker

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.widget.ScrollView
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.core.content.ContextCompat

class MainActivity : Activity() {
    private lateinit var apiUrl: EditText
    private lateinit var engineer: EditText
    private lateinit var token: EditText
    private lateinit var customer: EditText
    private val prefs by lazy { getSharedPreferences("tracker", MODE_PRIVATE) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(32, 32, 32, 24) }
        val scroll = ScrollView(this).apply { isFillViewport = true; addView(root) }
        root.addView(TextView(this).apply { text = "Field Engineer GPS Tracker"; textSize = 24f })
        root.addView(TextView(this).apply { text = "Enter the details provided by your manager. Start the journey while this app is open."; textSize = 15f; setPadding(0, 10, 0, 14) })
        apiUrl = field(root, "Secure API URL (https://…)", "api_url", "https://")
        engineer = field(root, "Engineer ID (engineer_1 … engineer_6)", "engineer", "engineer_1")
        token = field(root, "Personal tracking token", "token", "")
        customer = field(root, "Customer name (for visit buttons)", "customer", "")
        root.addView(Button(this).apply { text = "Start journey and GPS"; setOnClickListener { startTracking() } })
        root.addView(Button(this).apply { text = "Reached customer — start service"; setOnClickListener { event("Reached customer") } })
        root.addView(Button(this).apply { text = "Stop service — continue journey"; setOnClickListener { event("Service completed") } })
        root.addView(Button(this).apply { text = "End shift"; setOnClickListener { event("Shift ended", end = true) } })
        root.addView(TextView(this).apply { text = "Tracking runs as a visible Android location service. Keep its notification enabled. Location is sent every 15 seconds when available; unsent records are queued on this phone."; textSize = 13f; setPadding(0, 14, 0, 0) })
        setContentView(scroll)
    }

    private fun field(parent: LinearLayout, label: String, key: String, fallback: String): EditText {
        parent.addView(TextView(this).apply { text = label; setPadding(0, 10, 0, 2) })
        return EditText(this).also { input ->
            input.hint = label
            input.setText(prefs.getString(key, fallback))
            if (key == "token") input.inputType = 129
            parent.addView(input)
        }
    }

    private fun saveSettings() {
        prefs.edit()
            .putString("api_url", apiUrl.text.toString().trim().trimEnd('/'))
            .putString("engineer", engineer.text.toString().trim().lowercase())
            .putString("token", token.text.toString().trim())
            .putString("customer", customer.text.toString().trim())
            .apply()
    }

    private fun validSettings(): Boolean {
        saveSettings()
        val base = prefs.getString("api_url", "") ?: ""
        val id = prefs.getString("engineer", "") ?: ""
        val secret = prefs.getString("token", "") ?: ""
        if (!base.startsWith("https://") || !id.matches(Regex("engineer_[1-6]")) || secret.length < 12) {
            Toast.makeText(this, "Enter an HTTPS URL, valid engineer ID, and your personal token.", Toast.LENGTH_LONG).show()
            return false
        }
        return true
    }

    private fun startTracking() {
        if (!validSettings()) return
        val needed = mutableListOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION)
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) needed.add(Manifest.permission.POST_NOTIFICATIONS)
        val locationGranted = checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED || checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED
        val notificationNeeded = Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        if (!locationGranted || notificationNeeded) {
            requestPermissions(needed.toTypedArray(), 100)
            Toast.makeText(this, "Allow location and notification access, then tap Start journey again.", Toast.LENGTH_LONG).show()
            return
        }
        val intent = Intent(this, TrackingService::class.java).setAction(TrackingService.ACTION_START)
        ContextCompat.startForegroundService(this, intent)
        Toast.makeText(this, "Journey started. Leave the tracking notification active.", Toast.LENGTH_LONG).show()
    }

    private fun event(name: String, end: Boolean = false) {
        if (!validSettings()) return
        saveSettings()
        if (!prefs.getBoolean("tracking_active", false)) {
            Toast.makeText(this, "Start the GPS journey before recording service activity.", Toast.LENGTH_LONG).show()
            return
        }
        val intent = Intent(this, TrackingService::class.java).setAction(TrackingService.ACTION_EVENT)
            .putExtra("event", name).putExtra("customer", customer.text.toString().trim()).putExtra("end", end)
        try {
            startService(intent)
            if (end) Toast.makeText(this, "Shift ended. Pending records will sync when connected.", Toast.LENGTH_LONG).show()
        } catch (_: Exception) {
            Toast.makeText(this, "Start the GPS journey first, then record service events.", Toast.LENGTH_LONG).show()
        }
    }
}
