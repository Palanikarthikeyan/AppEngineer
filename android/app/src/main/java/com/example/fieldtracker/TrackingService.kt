package com.example.fieldtracker

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.os.Build
import android.os.IBinder
import android.os.Looper
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import java.util.UUID
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

class TrackingService : Service(), LocationListener {
    companion object {
        const val ACTION_START = "com.example.fieldtracker.START"
        const val ACTION_EVENT = "com.example.fieldtracker.EVENT"
        private const val CHANNEL = "gps_tracking"
        private const val NOTIFICATION_ID = 7001
    }

    private val prefs by lazy { getSharedPreferences("tracker", MODE_PRIVATE) }
    private val http = OkHttpClient.Builder().connectTimeout(8, TimeUnit.SECONDS).readTimeout(8, TimeUnit.SECONDS).build()
    private val worker = Executors.newSingleThreadExecutor()
    private var locationManager: LocationManager? = null
    private var connectivity: ConnectivityManager? = null
    private var networkCallback: ConnectivityManager.NetworkCallback? = null
    private var started = false

    override fun onCreate() {
        super.onCreate()
        createNotificationChannel()
        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(NOTIFICATION_ID, notification(), android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION)
        } else {
            startForeground(NOTIFICATION_ID, notification())
        }
        locationManager = getSystemService(LOCATION_SERVICE) as LocationManager
        registerConnectivity()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_START -> {
                if (!started) {
                    started = true
                    prefs.edit().putBoolean("tracking_active", true).apply()
                    enqueueEvent("Journey started", "")
                    beginLocationUpdates()
                }
            }
            null -> if (prefs.getBoolean("tracking_active", false) && !started) {
                started = true
                beginLocationUpdates()
            }
            ACTION_EVENT -> {
                val event = intent.getStringExtra("event") ?: ""
                val customer = intent.getStringExtra("customer") ?: ""
                enqueueEvent(event, customer)
                if (intent.getBooleanExtra("end", false)) {
                    prefs.edit().putBoolean("tracking_active", false).apply()
                    stopLocationUpdates()
                    stopForeground(STOP_FOREGROUND_REMOVE)
                    stopSelf()
                }
            }
        }
        return START_STICKY
    }

    private fun beginLocationUpdates() {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_COARSE_LOCATION) != PackageManager.PERMISSION_GRANTED) return
        try {
            val provider = if (ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED) LocationManager.GPS_PROVIDER else LocationManager.NETWORK_PROVIDER
            locationManager?.requestLocationUpdates(provider, 15_000L, 0f, this, Looper.getMainLooper())
            locationManager?.getLastKnownLocation(provider)?.let { onLocationChanged(it) }
        } catch (_: SecurityException) { }
    }

    override fun onLocationChanged(location: Location) {
        val recorded = Instant.ofEpochMilli(location.time).toString()
        val body = JSONObject()
            .put("sample_id", UUID.randomUUID().toString())
            .put("recorded_at", recorded)
            .put("latitude", location.latitude)
            .put("longitude", location.longitude)
            .put("accuracy", location.accuracy.toDouble())
        if (location.hasBearing()) body.put("heading", location.bearing.toDouble())
        if (location.hasSpeed()) body.put("speed", location.speed.toDouble())
        prefs.edit().putString("last_lat", location.latitude.toString()).putString("last_lon", location.longitude.toString()).apply()
        enqueue("/v1/locations", body)
        updateNotification("Last location: %.5f, %.5f".format(location.latitude, location.longitude))
    }

    private fun enqueueEvent(name: String, customer: String, details: String = "") {
        if (name.isBlank()) return
        val body = JSONObject().put("recorded_at", Instant.now().toString()).put("event", name).put("customer", customer).put("details", details)
        prefs.getString("last_lat", null)?.toDoubleOrNull()?.let { body.put("latitude", it) }
        prefs.getString("last_lon", null)?.toDoubleOrNull()?.let { body.put("longitude", it) }
        enqueue("/v1/events", body)
    }

    private fun enqueue(path: String, body: JSONObject) {
        synchronized(this) {
            val pending = JSONArray(prefs.getString("pending", "[]"))
            pending.put(JSONObject().put("path", path).put("body", body))
            prefs.edit().putString("pending", pending.toString()).apply()
        }
        flushQueue()
    }

    private fun flushQueue() {
        worker.execute task@ {
            while (true) {
                val pending = synchronized(this) { JSONArray(prefs.getString("pending", "[]")) }
                if (pending.length() == 0) return@task
                val item = pending.getJSONObject(0)
                try {
                    val base = prefs.getString("api_url", "") ?: ""
                    val token = prefs.getString("token", "") ?: ""
                    val media = "application/json; charset=utf-8".toMediaType()
                    val request = Request.Builder().url(base + item.getString("path"))
                        .header("X-Engineer-Token", token)
                        .post(item.getJSONObject("body").toString().toRequestBody(media)).build()
                    http.newCall(request).execute().use { response ->
                        if (!response.isSuccessful) return@task
                    }
                    synchronized(this) {
                        val latest = JSONArray(prefs.getString("pending", "[]"))
                        if (latest.length() > 0) latest.remove(0)
                        prefs.edit().putString("pending", latest.toString()).apply()
                    }
                } catch (_: Exception) {
                    return@task
                }
            }
        }
    }

    private fun registerConnectivity() {
        connectivity = getSystemService(CONNECTIVITY_SERVICE) as ConnectivityManager
        val callback = object : ConnectivityManager.NetworkCallback() {
            override fun onLost(network: Network) {
                if (prefs.getBoolean("is_offline", false)) return
                if (connectivity?.activeNetwork != null) return
                prefs.edit().putBoolean("is_offline", true).putLong("offline_started_at", System.currentTimeMillis()).apply()
                enqueueEvent("Connectivity lost", "")
            }
            override fun onAvailable(network: Network) {
                val manager = connectivity ?: return
                val caps = manager.getNetworkCapabilities(network)
                if (caps?.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) != true) return
                if (prefs.getBoolean("is_offline", false)) {
                    val start = prefs.getLong("offline_started_at", System.currentTimeMillis())
                    val minutes = ((System.currentTimeMillis() - start) / 60_000L).coerceAtLeast(0)
                    prefs.edit().putBoolean("is_offline", false).apply()
                    enqueueEvent("Connectivity restored", "", "Offline for $minutes minutes; reconnected at ${Instant.now()}")
                }
                flushQueue()
            }
        }
        networkCallback = callback
        try {
            val active = connectivity?.activeNetwork
            val hasInternet = active != null && connectivity?.getNetworkCapabilities(active)?.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) == true
            if (!hasInternet && !prefs.getBoolean("is_offline", false)) {
                prefs.edit().putBoolean("is_offline", true).putLong("offline_started_at", System.currentTimeMillis()).apply()
                enqueueEvent("Connectivity lost", "")
            }
            connectivity?.registerDefaultNetworkCallback(callback)
        } catch (_: Exception) { }
    }

    private fun stopLocationUpdates() { try { locationManager?.removeUpdates(this) } catch (_: Exception) { } }
    private fun notification(): Notification = NotificationCompat.Builder(this, CHANNEL)
        .setContentTitle("Field GPS tracking active")
        .setContentText("Location is recorded every 15 seconds during your journey")
        .setSmallIcon(android.R.drawable.ic_menu_mylocation)
        .setOngoing(true)
        .build()

    private fun updateNotification(text: String) {
        val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        manager.notify(NOTIFICATION_ID, NotificationCompat.Builder(this, CHANNEL)
            .setContentTitle("Field GPS tracking active").setContentText(text)
            .setSmallIcon(android.R.drawable.ic_menu_mylocation).setOngoing(true).build())
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= 26) {
            val channel = NotificationChannel(CHANNEL, "GPS tracking", NotificationManager.IMPORTANCE_LOW)
            (getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager).createNotificationChannel(channel)
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null
    override fun onDestroy() {
        stopLocationUpdates()
        try { networkCallback?.let { connectivity?.unregisterNetworkCallback(it) } } catch (_: Exception) { }
        worker.shutdown()
        super.onDestroy()
    }
}
