package expo.modules.fundmedevice

import android.os.Build
import android.security.keystore.KeyInfo
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import java.security.KeyFactory
import java.security.KeyStore

/** Runs on Android, exercising the real Keystore rather than a JS prompt stub. */
@RunWith(AndroidJUnit4::class)
class KeystoreIntegrationTest {
  @Test
  fun protectedKeyCannotSignWithoutUserAuthentication() {
    val deviceId = "fundme_integration_${System.nanoTime()}"
    val alias = DeviceSigningKey.alias(deviceId)
    val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
    try {
      assertTrue(DeviceSigningKey.create(deviceId).isNotEmpty())
      // Read the key handle from Android Keystore and check that its private bytes cannot be exported.
      val privateKey = store.getKey(alias, null)
      assertNull("The private key must not be exportable", privateKey.encoded)
      val info = KeyFactory.getInstance(privateKey.algorithm, "AndroidKeyStore")
        .getKeySpec(privateKey, KeyInfo::class.java)
      assertTrue(info.isUserAuthenticationRequired)
      assertEquals(if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) 0 else -1,
        info.userAuthenticationValidityDurationSeconds)
      var blocked = false
      try {
        val signer = DeviceSigningKey.signer(deviceId)
        signer.update("unauthorized payment".toByteArray())
        signer.sign()
      } catch (_: java.security.GeneralSecurityException) { blocked = true }
      assertTrue("Signing must require a BiometricPrompt CryptoObject", blocked)
    } finally { DeviceSigningKey.delete(deviceId) }
  }
}
