package ke.elimusuite.app.ui

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

val Brand = Color(0xFF10B981)
val BrandDark = Color(0xFF047857)
val Ink = Color(0xFF0F172A)
val Muted = Color(0xFF64748B)
val Ok = Color(0xFF15803D)
val Warn = Color(0xFFB45309)
val Bad = Color(0xFFDC2626)
val Info = Color(0xFF1D4ED8)

private val Light = lightColorScheme(
    primary = BrandDark, onPrimary = Color.White, primaryContainer = Color(0xFFD1FAE5), onPrimaryContainer = Color(0xFF064E3B),
    secondary = Info, background = Color(0xFFF8FAFC), surface = Color.White, surfaceVariant = Color(0xFFF1F5F9),
    onBackground = Ink, onSurface = Ink, onSurfaceVariant = Muted, outline = Color(0xFFE2E8F0), error = Bad,
)
private val Dark = darkColorScheme(
    primary = Brand, onPrimary = Color(0xFF052E1F), primaryContainer = Color(0xFF064E3B), onPrimaryContainer = Color(0xFFD1FAE5),
    secondary = Color(0xFF93C5FD), background = Color(0xFF0B1220), surface = Color(0xFF111827), surfaceVariant = Color(0xFF1F2937),
    onBackground = Color(0xFFE5E7EB), onSurface = Color(0xFFE5E7EB), onSurfaceVariant = Color(0xFF9CA3AF), outline = Color(0xFF374151), error = Color(0xFFF87171),
)

@Composable
fun ElimuTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = if (isSystemInDarkTheme()) Dark else Light, content = content)
}
