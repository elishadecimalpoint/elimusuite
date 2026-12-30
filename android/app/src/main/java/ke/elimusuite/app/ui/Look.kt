package ke.elimusuite.app.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

// Building blocks for the dashboard, profile and messages screens. They use the app's green theme (Brand / BrandDark).

/** Green welcome card at the top of the dashboard, with an optional white button. */
@Composable
fun WelcomeBanner(title: String, subtitle: String, icon: ImageVector, actionLabel: String? = null, onAction: () -> Unit = {}) {
    Box(
        Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp)
            .clip(RoundedCornerShape(20.dp))
            .background(Brush.linearGradient(listOf(BrandDark, Brand))),
    ) {
        Icon(icon, null, tint = Color.White.copy(alpha = 0.18f), modifier = Modifier.align(Alignment.CenterEnd).padding(end = 14.dp).size(96.dp))
        Column(Modifier.padding(20.dp)) {
            Text(title, color = Color.White, fontSize = 22.sp, fontWeight = FontWeight.Bold)
            Text(subtitle, color = Color.White.copy(alpha = 0.92f), fontSize = 14.sp, modifier = Modifier.padding(top = 4.dp, end = 72.dp))
            if (actionLabel != null) {
                Spacer(Modifier.height(14.dp))
                Text(
                    actionLabel, color = BrandDark, fontSize = 13.sp, fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.clip(RoundedCornerShape(20.dp)).background(Color.White).clickable { onAction() }.padding(horizontal = 16.dp, vertical = 8.dp),
                )
            }
        }
    }
}

/** A heading such as "Overview" or "Today's schedule" with an optional green "View all" link. */
@Composable
fun SectionHeader(title: String, action: String? = null, onAction: () -> Unit = {}) {
    Row(Modifier.fillMaxWidth().padding(start = 20.dp, end = 20.dp, top = 18.dp, bottom = 6.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(title, fontSize = 17.sp, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
        if (action != null) {
            Text(action, color = MaterialTheme.colorScheme.primary, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.clickable { onAction() })
        }
    }
}

/** One of the small number tiles in the overview grid: round icon, big number, label. */
@Composable
fun OverviewTile(label: String, value: String, icon: ImageVector, tint: Color, modifier: Modifier = Modifier, onClick: () -> Unit) {
    Card(
        onClick = onClick, modifier = modifier, shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), elevation = CardDefaults.cardElevation(1.dp),
    ) {
        Column(Modifier.fillMaxWidth().padding(vertical = 14.dp, horizontal = 6.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            IconBadge(icon, tint)
            Spacer(Modifier.height(8.dp))
            Text(value, fontSize = 19.sp, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(label, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}

/** Round avatar showing initials. */
@Composable
fun AvatarCircle(name: String, diameter: Dp = 44.dp, tint: Color = Brand) {
    Box(Modifier.size(diameter).background(tint.copy(alpha = 0.15f), CircleShape), contentAlignment = Alignment.Center) {
        Text(initialsOf(name), color = tint, fontWeight = FontWeight.Bold, fontSize = (diameter.value * 0.36f).sp)
    }
}

/** A labelled line of the "Information" card on the profile screen. */
@Composable
fun InfoRow(icon: ImageVector, label: String, value: String) {
    Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        Icon(icon, null, tint = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.size(20.dp))
        Spacer(Modifier.width(12.dp))
        Text(label, color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 13.sp, modifier = Modifier.width(92.dp))
        Text(value, fontWeight = FontWeight.Medium, fontSize = 14.sp, textAlign = TextAlign.End, modifier = Modifier.weight(1f))
    }
}

/** Ring chart: a coloured arc for `fraction` (0 to 1) of the circle, with a label in the middle. */
@Composable
fun Donut(fraction: Float, label: String, color: Color = Brand, diameter: Dp = 96.dp, thickness: Dp = 10.dp) {
    val track = MaterialTheme.colorScheme.outline
    Box(Modifier.size(diameter), contentAlignment = Alignment.Center) {
        Canvas(Modifier.size(diameter)) {
            val stroke = thickness.toPx()
            val arc = Size(this.size.width - stroke, this.size.height - stroke)
            val corner = Offset(stroke / 2, stroke / 2)
            drawArc(track, 0f, 360f, false, corner, arc, style = Stroke(stroke))
            drawArc(color, -90f, 360f * fraction.coerceIn(0f, 1f), false, corner, arc, style = Stroke(stroke, cap = StrokeCap.Round))
        }
        Text(label, fontWeight = FontWeight.Bold, fontSize = 18.sp)
    }
}

fun initialsOf(name: String): String {
    val parts = name.trim().split(" ").filter { it.isNotBlank() }
    return when {
        parts.isEmpty() -> "?"
        parts.size == 1 -> parts[0].take(2).uppercase()
        else -> (parts[0].take(1) + parts[1].take(1)).uppercase()
    }
}

/** Short money for small tiles: 124,000 becomes "124K" and 1,500,000 becomes "1.5M". */
fun shortKes(v: Double): String = when {
    v >= 1_000_000 -> "%.1fM".format(v / 1_000_000)
    v >= 10_000 -> "%.0fK".format(v / 1_000)
    v >= 1_000 -> "%.1fK".format(v / 1_000)
    else -> "%.0f".format(v)
}
