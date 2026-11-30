package expo.modules.fundmedevice

import android.util.Base64
import androidx.biometric.BiometricManager
import androidx.biometric.BiometricPrompt
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity
import expo.modules.kotlin.Promise
import expo.modules.kotlin.functions.Queues
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition

/** Each signature requires a strong biometric through Android's CryptoObject. */
class FundMeDeviceModule : Module() {
  private var activePrompt: BiometricPrompt? = null
  private var activePromise: Promise? = null

  override fun definition() = ModuleDefinition {
    Name("FundMeDevice")

    AsyncFunction("isAvailable") {
      val context = requireNotNull(appContext.reactContext)
      BiometricManager.from(context).canAuthenticate(
        BiometricManager.Authenticators.BIOMETRIC_STRONG
      ) == BiometricManager.BIOMETRIC_SUCCESS
    }

    AsyncFunction("createKey") { deviceId: String ->
      Base64.encodeToString(DeviceSigningKey.create(deviceId), Base64.NO_WRAP)
    }

    AsyncFunction("deleteKey") { deviceId: String ->
      DeviceSigningKey.delete(deviceId)
    }

    // Pass the signing operation to the biometric prompt so approval authorizes this specific challenge.
    AsyncFunction("sign") { deviceId: String, payload: String, title: String, cancelLabel: String, promise: Promise ->
      if (activePromise != null) {
        promise.reject("biometric_busy", "Another device confirmation is in progress.", null)
        return@AsyncFunction
      }
      try {
        require(payload.startsWith("fundme-confirm-v1\n") && payload.length <= 2048)
        val activity = appContext.currentActivity as? FragmentActivity
          ?: throw IllegalStateException("The application must be in the foreground.")
        val signer = DeviceSigningKey.signer(deviceId)
        activePromise = promise
        val prompt = BiometricPrompt(activity, ContextCompat.getMainExecutor(activity),
          object : BiometricPrompt.AuthenticationCallback() {
            override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
              val current = activePromise ?: return
              activePromise = null
              activePrompt = null
              try {
                val authenticatedSigner = result.cryptoObject?.signature
                  ?: throw IllegalStateException("The device did not authorize this signature.")
                authenticatedSigner.update(payload.toByteArray(Charsets.UTF_8))
                current.resolve(Base64.encodeToString(authenticatedSigner.sign(), Base64.NO_WRAP))
              } catch (_: Exception) {
                current.reject("biometric_key_invalid", "Use your PIN and enable biometrics again.", null)
              }
            }

            override fun onAuthenticationError(errorCode: Int, errString: CharSequence) {
              val current = activePromise
              activePromise = null
              activePrompt = null
              current?.reject("biometric_cancelled", "Device confirmation was not completed.", null)
            }
          })
        activePrompt = prompt
        val info = BiometricPrompt.PromptInfo.Builder()
          .setTitle(title)
          .setNegativeButtonText(cancelLabel)
          .setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG)
          .setConfirmationRequired(true)
          .build()
        prompt.authenticate(info, BiometricPrompt.CryptoObject(signer))
      } catch (_: Exception) {
        activePromise = null
        activePrompt = null
        promise.reject("biometric_key_invalid", "Use your PIN and enable biometrics again.", null)
      }
    }.runOnQueue(Queues.MAIN)

    // Release resources associated with an outstanding native prompt when the module is destroyed.
    OnDestroy {
      activePrompt?.cancelAuthentication()
      activePromise?.reject("biometric_cancelled", "Device confirmation was interrupted.", null)
      activePromise = null
      activePrompt = null
    }
  }
}
