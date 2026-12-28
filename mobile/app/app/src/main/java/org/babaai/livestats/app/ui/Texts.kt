package org.babaai.livestats.app.ui

import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import org.babaai.livestats.app.R
import org.babaai.livestats.ui.common.StatsTexts

/** Texts of the shared components (mobile/ui-common) from this app's string resources. */
@Composable
fun statsTexts() = StatsTexts(
    made = stringResource(R.string.kind_made),
    missed = stringResource(R.string.kind_missed),
    shot = stringResource(R.string.kind_shot),
    rebound = stringResource(R.string.kind_rebound),
    assist = stringResource(R.string.kind_assist),
    turnover = stringResource(R.string.kind_turnover),
    noTeam = stringResource(R.string.no_team),
    noTeamHeader = stringResource(R.string.no_team_header),
    byHand = stringResource(R.string.tag_by_hand),
    corrected = stringResource(R.string.tag_corrected),
    deleted = stringResource(R.string.tag_deleted),
    confirmed = stringResource(R.string.tag_confirmed),
    confFormat = stringResource(R.string.tag_conf),
    okChip = stringResource(R.string.ok_chip),
    emptyLog = stringResource(R.string.empty_log),
    unknown = stringResource(R.string.unknown),
    team = stringResource(R.string.label_team),
    type = stringResource(R.string.label_type),
    player = stringResource(R.string.label_player),
    time = stringResource(R.string.label_time),
    delete = stringResource(R.string.delete),
    confirm = stringResource(R.string.confirm),
    save = stringResource(R.string.save),
    eventAtFormat = stringResource(R.string.event_at),
    deletedSuffix = stringResource(R.string.deleted_suffix),
    asLogged = stringResource(R.string.as_logged),
    correctionsFormat = stringResource(R.string.corrections_count),
    deletedHint = stringResource(R.string.deleted_hint),
    colNumber = "#",
    colPoints = stringResource(R.string.col_points),
    teamTotal = stringResource(R.string.team_total),
    seconds = "s",
)
