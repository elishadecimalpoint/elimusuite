package ke.elimusuite.app.ui

import android.content.Intent
import android.net.Uri
import android.os.Build
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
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
import androidx.compose.material.icons.filled.Visibility
import androidx.compose.material.icons.filled.VisibilityOff
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import ke.elimusuite.app.R
import ke.elimusuite.app.data.ApiException
import ke.elimusuite.app.data.Elimu
import ke.elimusuite.app.data.LoginReply

@Composable
fun LoginScreen(onSignedIn: () -> Unit) {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    var username by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var show by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var challenge by remember { mutableStateOf<LoginReply?>(null) }
    var code by remember { mutableStateOf("") }
    val device = "${Build.MANUFACTURER} ${Build.MODEL}".trim()

    suspend fun finish(token: String) {
        Elimu.session.signIn(token)
        Elimu.refreshMe()
        onSignedIn()
    }

    fun submit() {
        if (busy) return
        busy = true; error = null
        scope.launch {
            try {
                val ch = challenge
                if (ch == null) {
                    val r = Elimu.api.post("auth/login", buildJsonObject { put("username", username.trim()); put("password", password); put("device", device) }, LoginReply.serializer())
                    if (r.twoFactor) challenge = r else finish(r.token ?: throw ApiException(500, "Sign-in failed."))
                } else {
                    val r = Elimu.api.post("auth/verify", buildJsonObject { put("challenge", ch.challenge ?: ""); put("code", code.trim()) }, LoginReply.serializer())
                    finish(r.token ?: throw ApiException(500, "Sign-in failed."))
                }
            } catch (e: ApiException) {
                error = e.message
                if (e.status == 401 && challenge != null) { challenge = null; code = "" }
            } catch (e: Exception) {
                error = "Sign-in failed. Try again."
            } finally {
                busy = false
            }
        }
    }

    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).imePadding().padding(28.dp),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center,
    ) {
        Spacer(Modifier.height(40.dp))
        Image(painterResource(R.drawable.logo), null, Modifier.size(76.dp))
        Spacer(Modifier.height(16.dp))
        Text("ElimuSuite", fontSize = 28.sp, fontWeight = FontWeight.Bold)
        Text(if (challenge == null) "Sign in with your school account" else "Enter the code sent by SMS to ${challenge?.phoneHint ?: "your phone"}",
             color = MaterialTheme.colorScheme.onSurfaceVariant, textAlign = TextAlign.Center)
        Spacer(Modifier.height(28.dp))
        if (challenge == null) {
            OutlinedTextField(username, { username = it }, label = { Text("Username") }, singleLine = true, modifier = Modifier.fillMaxWidth(),
                              keyboardOptions = KeyboardOptions(imeAction = ImeAction.Next))
            Spacer(Modifier.height(12.dp))
            OutlinedTextField(password, { password = it }, label = { Text("Password") }, singleLine = true, modifier = Modifier.fillMaxWidth(),
                              visualTransformation = if (show) VisualTransformation.None else PasswordVisualTransformation(),
                              keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Done),
                              trailingIcon = { IconButton(onClick = { show = !show }) { Icon(if (show) Icons.Filled.VisibilityOff else Icons.Filled.Visibility, "Show password") } })
        } else {
            OutlinedTextField(code, { v -> code = v.filter { it.isDigit() }.take(6) }, label = { Text("6-digit code") }, singleLine = true,
                              modifier = Modifier.fillMaxWidth(), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword))
            Text("The code expires in ${challenge?.minutes ?: 5} minutes. Never share it with anyone.", style = MaterialTheme.typography.bodySmall,
                 color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 6.dp))
        }
        if (error != null) Text(error!!, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(top = 12.dp), textAlign = TextAlign.Center)
        Spacer(Modifier.height(20.dp))
        Button(onClick = { submit() }, enabled = !busy && (if (challenge == null) username.isNotBlank() && password.isNotEmpty() else code.length == 6),
               modifier = Modifier.fillMaxWidth().height(52.dp)) {
            if (busy) CircularProgressIndicator(Modifier.size(22.dp), strokeWidth = 2.dp, color = MaterialTheme.colorScheme.onPrimary)
            else Text(if (challenge == null) "Sign in" else "Confirm")
        }
        if (challenge != null) {
            Row {
                TextButton(onClick = {
                    scope.launch {
                        runCatching { Elimu.api.raw("auth/verify", body = buildJsonObject { put("challenge", challenge?.challenge ?: ""); put("resend", true) }) }
                            .onSuccess { error = "A new code has been sent." }.onFailure { error = it.message }
                    }
                }) { Text("Send a new code") }
                TextButton(onClick = { challenge = null; code = ""; error = null }) { Text("Use another account") }
            }
        }
        Spacer(Modifier.height(36.dp))
        Text("Need help signing in?", color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 13.sp)
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.padding(top = 8.dp)) {
            OutlinedButton(onClick = { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://wa.me/254728907096"))) }) { Text("WhatsApp us") }
            OutlinedButton(onClick = { context.startActivity(Intent(Intent.ACTION_DIAL, Uri.parse("tel:+254728907096"))) }) { Text("Call us") }
        }
    }
}
