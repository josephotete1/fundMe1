package expo.modules.fundmedevice

import android.os.Build
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.PrivateKey
import java.security.Signature
import java.security.spec.ECGenParameterSpec

/** Shared by the Expo bridge and Android instrumentation tests. */
internal object DeviceSigningKey {
  fun alias(deviceId: String): String {
    require(deviceId.matches(Regex("[A-Za-z0-9_-]{16,128}")))
    return "fundme.biometric.$deviceId"
  }

  private fun store(): KeyStore = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }

  // Generate the private signing key inside Android Keystore and return its encoded public key for enrollment.
  fun create(deviceId: String): ByteArray {
    val name = alias(deviceId)
    delete(deviceId)
    val spec = KeyGenParameterSpec.Builder(name, KeyProperties.PURPOSE_SIGN)
      .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
      .setDigests(KeyProperties.DIGEST_SHA256)
      .setUserAuthenticationRequired(true)
      .setInvalidatedByBiometricEnrollment(true)
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
      spec.setUserAuthenticationParameters(0, KeyProperties.AUTH_BIOMETRIC_STRONG)
    } else {
      @Suppress("DEPRECATION")
      spec.setUserAuthenticationValidityDurationSeconds(-1)
    }
    return KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, "AndroidKeyStore").run {
      initialize(spec.build())
      generateKeyPair().public.encoded
    }
  }

  fun delete(deviceId: String) { store().deleteEntry(alias(deviceId)) }

  // Initialize a signature operation that Android can authorize through a biometric prompt.
  fun signer(deviceId: String): Signature {
    val key = store().getKey(alias(deviceId), null) as? PrivateKey
      ?: throw IllegalStateException("Enable biometrics on this device first.")
    return Signature.getInstance("SHA256withECDSA").apply { initSign(key) }
  }
}
