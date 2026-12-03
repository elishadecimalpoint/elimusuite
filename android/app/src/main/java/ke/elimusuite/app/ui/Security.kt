package ke.elimusuite.app.ui

import androidx.activity.compose.BackHandler
import androidx.biometric.BiometricManager
import androidx.biometric.BiometricManager.Authenticators.BIOMETRIC_WEAK
import androidx.biometric.BiometricManager.Authenticators.DEVICE_CREDENTIAL
import androidx.biometric.BiometricPrompt
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import ke.elimusuite.app.R
import ke.elimusuite.app.data.ApiException
import ke.elimusuite.app.data.CodeSent
import ke.elimusuite.app.data.Elimu

/** Six-digit SMS code box used by the re-check screen and the payment confirmation. */
@Composable
fun CodeField(code: String, onChange: (String) -> Unit) {
    OutlinedTextField(code, { v -> onChange(v.filter { it.isDigit() }.take(6)) }, label = { Text("6-digit code") }, singleLine = true,
                      modifier = Modifier.fillMaxWidth(), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword))
}

/**
 * Shown over the app when the school's rules ask for a fresh SMS check (bursars twice a week, other staff and parents
 * monthly; principals sign in with a code every time). The account stays signed in and offline work is kept.
 */
@Composable
fun ReverifyScreen() {
    var sent by remember { mutableStateOf<CodeSent?>(null) }
    var code by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()

    fun send() {
        busy = true; error = null
        scope.launch {
            try { sent = Elimu.api.post("auth/reverify", JsonObject(emptyMap()), CodeSent.serializer()) }
            catch (e: ApiException) { error = e.message }
            finally { busy = false }
        }
    }
    LaunchedEffect(Unit) { send() }
    BackHandler {}   // the screens underneath stay closed until the code is confirmed

    Surface(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).imePadding().padding(28.dp),
               horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
            Spacer(Modifier.height(40.dp))
            Icon(Icons.Filled.Lock, null, tint = Brand, modifier = Modifier.size(56.dp))
            Spacer(Modifier.height(14.dp))
            Text("Confirm it's you", fontSize = 24.sp, fontWeight = FontWeight.Bold)
            Text(sent?.let { "For your security we sent a code by SMS to ${it.phoneHint}." } ?: "Sending a code to your phone…",
                 color = MaterialTheme.colorScheme.onSurfaceVariant, textAlign = TextAlign.Center, modifier = Modifier.padding(top = 6.dp))
            Spacer(Modifier.height(22.dp))
            CodeField(code) { code = it }
            if (error != null) Text(error!!, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(top = 10.dp), textAlign = TextAlign.Center)
            Spacer(Modifier.height(18.dp))
            Button(enabled = !busy && code.length == 6, modifier = Modifier.fillMaxWidth().height(52.dp), onClick = {
                busy = true; error = null
                scope.launch {
                    try {
                        Elimu.api.raw("auth/reverify/confirm", body = buildJsonObject { put("code", code) })
                        Elimu.session.reverified()
                        Elimu.reloadAll()
                        runCatching { Elimu.refreshMe() }
                        runCatching { Elimu.outbox.flush() }
                    } catch (e: ApiException) { error = e.message; code = "" }
                    finally { busy = false }
                }
            }) { Text(if (busy) "Checking…" else "Continue") }
            TextButton(enabled = !busy, onClick = { send() }) { Text("Send a new code") }
            TextButton(onClick = { scope.launch { Elimu.signOut() } }) { Text("Sign out", color = Bad) }
            Text("Never share this code. ElimuSuite staff will never ask for it.", fontSize = 12.sp,
                 color = MaterialTheme.colorScheme.onSurfaceVariant, textAlign = TextAlign.Center, modifier = Modifier.padding(top = 16.dp))
        }
    }
}

/** Asks for the SMS code the server just sent to confirm one money transaction. */
@Composable
fun ConfirmCodeDialog(hint: String, busy: Boolean, error: String?, onConfirm: (String) -> Unit, onResend: () -> Unit, onCancel: () -> Unit) {
    var code by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = { if (!busy) onCancel() },
        icon = { Icon(Icons.Filled.Lock, null, tint = Brand) },
        title = { Text("Confirm this payment") },
        text = {
            Column {
                Text("Enter the code we sent by SMS to ${hint.ifBlank { "your phone" }}.")
                Spacer(Modifier.height(12.dp))
                CodeField(code) { code = it }
                if (error != null) Text(error, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(top = 8.dp))
                TextButton(enabled = !busy, onClick = { code = ""; onResend() }) { Text("Send a new code") }
            }
        },
        confirmButton = { TextButton(enabled = !busy && code.length == 6, onClick = { onConfirm(code) }) { Text(if (busy) "Confirming…" else "Confirm") } },
        dismissButton = { TextButton(enabled = !busy, onClick = onCancel) { Text("Cancel") } },
    )
}

/** The phone's own fingerprint / face / PIN guarding the app, so a lost or borrowed phone does not open school records. */
object AppLock {
    private const val KINDS = BIOMETRIC_WEAK or DEVICE_CREDENTIAL

    fun available(activity: FragmentActivity): Boolean =
        BiometricManager.from(activity).canAuthenticate(KINDS) == BiometricManager.BIOMETRIC_SUCCESS

    fun prompt(activity: FragmentActivity, onUnlocked: () -> Unit) {
        val prompt = BiometricPrompt(activity, ContextCompat.getMainExecutor(activity), object : BiometricPrompt.AuthenticationCallback() {
            override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) = onUnlocked()
        })
        prompt.authenticate(BiometricPrompt.PromptInfo.Builder()
            .setTitle("Unlock ElimuSuite")
            .setSubtitle("Use your fingerprint, face or phone PIN")
            .setAllowedAuthenticators(KINDS)
            .build())
    }
}

@Composable
fun LockedScreen(onUnlock: () -> Unit) {
    LaunchedEffect(Unit) { onUnlock() }
    BackHandler {}
    Surface(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxSize().padding(28.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
            Image(painterResource(R.drawable.logo), null, Modifier.size(76.dp))
            Spacer(Modifier.height(16.dp))
            Text("ElimuSuite is locked", fontSize = 22.sp, fontWeight = FontWeight.Bold)
            Text("Unlock with your fingerprint, face or phone PIN.", color = MaterialTheme.colorScheme.onSurfaceVariant, textAlign = TextAlign.Center)
            Spacer(Modifier.height(24.dp))
            Button(onClick = onUnlock, modifier = Modifier.fillMaxWidth().height(52.dp)) { Text("Unlock") }
        }
    }
}
