package org.babaai.livestats.app.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ProvideTextStyle
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.ExperimentalTextApi
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontVariation
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import org.babaai.livestats.app.R

/**
 * The FREIBEUTER design (store/design/freibeuter/README.md, "In the app"): night blue background,
 * yellow main buttons, pink second colour, orange ball. The app stays dark, the panels lie on the
 * camera picture; the team colours from the setup mark the teams.
 */
object Baba {
    /** night blue */
    val Navy = Color(0xFF0E1838)
    /** cards, panels: a little lighter than the background */
    val NavySurface = Color(0xFF17254C)
    val NavyHigh = Color(0xFF21325F)
    val NavyHighest = Color(0xFF2B3D70)
    val Outline = Color(0xFF4A5B8C)
    /** main buttons, black text */
    val Yellow = Color(0xFFF3FF6B)
    /** second colour, black text */
    val Pink = Color(0xFFFDD8FE)
    val Orange = Color(0xFFFD9151)
    /** only as an area with white or yellow text, never as text on night blue */
    val Blue = Color(0xFF2547FF)
    /** only as an area with white text, never as text on night blue */
    val Purple = Color(0xFF7A06D5)
    /** black text */
    val Green = Color(0xFF34BB90)
    val White = Color(0xFFFFFFFF)
    val Black = Color(0xFF000000)
    /** secondary text on navy (contrast > 7:1) */
    val Muted = Color(0xFFB9C3DE)
    val Error = Color(0xFFFF6B6B)

    /** overlay panels on the camera picture: navy, 88 % opaque */
    val Panel = Color(0xE00E1838)
}

private val scheme = darkColorScheme(
    primary = Baba.Yellow,
    onPrimary = Baba.Black,
    primaryContainer = Baba.Blue,
    onPrimaryContainer = Baba.Yellow,
    inversePrimary = Baba.Blue,
    secondary = Baba.Pink,
    onSecondary = Baba.Black,
    secondaryContainer = Baba.Purple,
    onSecondaryContainer = Baba.White,
    tertiary = Baba.Orange,
    onTertiary = Baba.Black,
    tertiaryContainer = Color(0xFF6B3415),
    onTertiaryContainer = Color(0xFFFFDBC8),
    background = Baba.Navy,
    onBackground = Baba.White,
    surface = Baba.Navy,
    onSurface = Baba.White,
    surfaceVariant = Baba.NavyHigh,
    onSurfaceVariant = Baba.Muted,
    surfaceTint = Baba.Yellow,
    inverseSurface = Baba.White,
    inverseOnSurface = Baba.Navy,
    error = Baba.Error,
    onError = Baba.Navy,
    errorContainer = Color(0xFF5C1A1A),
    onErrorContainer = Color(0xFFFFDAD6),
    outline = Baba.Outline,
    outlineVariant = Color(0xFF2E3E6B),
    scrim = Color(0xFF000000),
    surfaceBright = Baba.NavyHighest,
    surfaceDim = Baba.Navy,
    surfaceContainerLowest = Color(0xFF0B1430),
    surfaceContainerLow = Color(0xFF142147),
    surfaceContainer = Baba.NavySurface,
    surfaceContainerHigh = Baba.NavyHigh,
    surfaceContainerHighest = Baba.NavyHighest,
)

/**
 * Fonts of the website (SIL Open Font License, texts in assets/licenses). Archivo as two static instances of the
 * website's variable font; IBM Plex Sans unchanged from Google Fonts (variable, "Plex" is a reserved font name).
 */
@OptIn(ExperimentalTextApi::class)
object BabaFonts {
    /** headlines, big numbers: Archivo narrow (width 62), 900 */
    val Headline = FontFamily(Font(R.font.archivo_narrow_black, FontWeight.Black))
    /** names and claims: Archivo wide (width 125), 800 */
    val Name = FontFamily(Font(R.font.archivo_wide_extrabold, FontWeight.ExtraBold))
    /** text: IBM Plex Sans 400, labels 600; the variable font covers every weight from 100 to 700 */
    val Text = FontFamily((100..700 step 100).map { w ->
        Font(R.font.ibm_plex_sans, FontWeight(w), variationSettings = FontVariation.Settings(FontVariation.weight(w)))
    })
}

private val typography = Typography().let { t ->
    // IBM Plex Sans is wider than Roboto: body text without the extra letter spacing of the Material defaults
    fun TextStyle.text(w: FontWeight? = fontWeight) = copy(fontFamily = BabaFonts.Text, fontWeight = w,
        letterSpacing = if (this == t.bodyLarge || this == t.bodyMedium || this == t.bodySmall) 0.sp else letterSpacing)
    fun TextStyle.head() = copy(fontFamily = BabaFonts.Headline, fontWeight = FontWeight.Black)
    t.copy(
        displayLarge = t.displayLarge.head(), displayMedium = t.displayMedium.head(), displaySmall = t.displaySmall.head(),
        headlineLarge = t.headlineLarge.head(), headlineMedium = t.headlineMedium.head(), headlineSmall = t.headlineSmall.head(),
        titleLarge = t.titleLarge.text(FontWeight.SemiBold),
        titleMedium = t.titleMedium.text(FontWeight.SemiBold),
        titleSmall = t.titleSmall.text(FontWeight.SemiBold),
        bodyLarge = t.bodyLarge.text(), bodyMedium = t.bodyMedium.text(), bodySmall = t.bodySmall.text(),
        labelLarge = t.labelLarge.text(FontWeight.SemiBold),
        labelMedium = t.labelMedium.text(FontWeight.SemiBold),
        labelSmall = t.labelSmall.text(FontWeight.SemiBold),
    )
}

@Composable
fun AppTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = scheme, typography = typography) {
        // plain Text() without a style uses bodyLarge, so IBM Plex Sans is the default everywhere
        ProvideTextStyle(typography.bodyLarge, content)
    }
}
