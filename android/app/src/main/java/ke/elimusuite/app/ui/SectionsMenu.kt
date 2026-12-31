package ke.elimusuite.app.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowDropDown
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import android.net.Uri
import ke.elimusuite.app.data.MenuSection

fun webRoute(url: String): String = "web?path=" + Uri.encode(url)

/** One section's pages as a grid in a bottom sheet. `first` holds the app's own screens, shown before the web pages. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SectionDropdown(section: MenuSection, expanded: Boolean, onDismiss: () -> Unit, open: (String) -> Unit, first: List<Pair<String, String>> = emptyList()) {
    if (!expanded) return
    ModalBottomSheet(onDismissRequest = onDismiss) {
        LazyVerticalGrid(
            columns = GridCells.Fixed(2), modifier = Modifier.fillMaxWidth(),
            contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 32.dp),
            horizontalArrangement = Arrangement.spacedBy(10.dp), verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            item(span = { GridItemSpan(maxLineSpan) }) { Text(section.title, fontWeight = FontWeight.Bold, fontSize = 18.sp) }
            items(first) { (label, route) -> PageTile(label) { onDismiss(); open(route) } }
            section.entries.forEach { e ->
                if (e.heading != null) {
                    item(span = { GridItemSpan(maxLineSpan) }) {
                        Text(e.heading.uppercase(), Modifier.padding(top = 6.dp), fontSize = 11.sp, fontWeight = FontWeight.Bold,
                             color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                } else if (e.url != null) {
                    item { PageTile(e.label.orEmpty()) { onDismiss(); open(webRoute(e.url)) } }
                }
            }
        }
    }
}

@Composable
private fun PageTile(label: String, onClick: () -> Unit) {
    Card(onClick = onClick, modifier = Modifier.fillMaxWidth().height(64.dp),
         colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)) {
        Box(Modifier.fillMaxSize().padding(horizontal = 8.dp), contentAlignment = Alignment.Center) {
            Text(label, textAlign = TextAlign.Center, fontSize = 14.sp, fontWeight = FontWeight.Medium, maxLines = 2)
        }
    }
}

/** Sections as a two-column grid; tapping a tile drops down its pages. */
@Composable
fun SectionGrid(sections: List<MenuSection>, shortcuts: Map<String, List<Pair<String, String>>>, open: (String) -> Unit) {
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        sections.chunked(2).forEach { row ->
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                row.forEach { s ->
                    Box(Modifier.weight(1f)) {
                        var expanded by remember { mutableStateOf(false) }
                        Card(onClick = { expanded = true }, modifier = Modifier.fillMaxWidth(),
                             colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), elevation = CardDefaults.cardElevation(1.dp)) {
                            Row(Modifier.fillMaxWidth().padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                                Text(s.title, Modifier.weight(1f), fontWeight = FontWeight.SemiBold, fontSize = 15.sp)
                                Icon(Icons.Filled.ArrowDropDown, "Show pages")
                            }
                        }
                        SectionDropdown(s, expanded, { expanded = false }, open, shortcuts[s.key].orEmpty())
                    }
                }
                if (row.size == 1) Spacer(Modifier.weight(1f))
            }
        }
    }
}
