package ke.elimusuite.app.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import ke.elimusuite.app.data.Notices

/** The school's notices and messages, laid out as a chat-style list: avatar, title, preview, date and an unread dot. */
@Composable
fun MessagesScreen(padding: PaddingValues) {
    val loader = rememberApi("notices", Notices.serializer())
    var unreadOnly by remember { mutableStateOf(false) }
    LoadBox(loader, Modifier.padding(padding)) { n ->
        val list = if (unreadOnly) n.items.filter { it.unread } else n.items
        Row(Modifier.padding(horizontal = 16.dp, vertical = 10.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterPill("All", !unreadOnly) { unreadOnly = false }
            FilterPill("Unread (${n.items.count { it.unread }})", unreadOnly) { unreadOnly = true }
        }
        if (list.isEmpty()) Empty(if (unreadOnly) "No unread messages." else "No messages from the school yet.")
        LazyColumn(contentPadding = PaddingValues(bottom = 16.dp)) {
            items(list, key = { it.id }) { item ->
                Panel {
                    Row(verticalAlignment = Alignment.Top) {
                        AvatarCircle(item.title.ifBlank { "School" })
                        Column(Modifier.weight(1f).padding(start = 12.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Text(item.title, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                                Text(item.date.take(10), fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(start = 8.dp))
                            }
                            val meta = listOf(item.learner, item.venue).filter { it.isNotBlank() }.joinToString(" · ")
                            if (meta.isNotBlank()) Text(meta, fontSize = 12.sp, color = MaterialTheme.colorScheme.primary, modifier = Modifier.padding(top = 2.dp))
                            if (item.body.isNotBlank()) {
                                Text(item.body, fontSize = 14.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 3, overflow = TextOverflow.Ellipsis,
                                     modifier = Modifier.padding(top = 4.dp))
                            }
                        }
                        if (item.unread) Box(Modifier.padding(start = 8.dp, top = 6.dp).size(10.dp).background(MaterialTheme.colorScheme.primary, CircleShape))
                    }
                }
            }
        }
    }
}

@Composable
private fun FilterPill(text: String, selected: Boolean, onClick: () -> Unit) {
    val back = if (selected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.surfaceVariant
    val front = if (selected) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onSurfaceVariant
    Text(text, color = front, fontSize = 13.sp, fontWeight = FontWeight.SemiBold,
         modifier = Modifier.clip(RoundedCornerShape(20.dp)).background(back).clickable(onClick = onClick).padding(horizontal = 14.dp, vertical = 7.dp))
}
