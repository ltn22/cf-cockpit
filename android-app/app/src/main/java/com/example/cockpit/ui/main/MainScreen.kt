package com.example.cockpit.ui.main

import androidx.compose.animation.core.*
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.LocalIndication
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Path
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation3.runtime.NavKey
import com.example.cockpit.model.ConnectionState
import com.example.cockpit.model.ServerSession
import com.example.cockpit.model.Transducer
import com.example.cockpit.model.TimeSeriesPoint
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.foundation.gestures.detectDragGestures

// Premium harmonious dark palette colors
val DeepBackground = Color(0xFF0F0F1A)
val CardBackground = Color(0xFF19192C)
val BorderColor = Color(0xFF2E2E4B)
val TextPrimary = Color(0xFFFFFFFF)
val TextSecondary = Color(0xFF8C8CA8)
val AccentCyan = Color(0xFF00F0FF)
val AccentPurple = Color(0xFF9D4EDD)
val NeonGreen = Color(0xFF39FF14)
val NeonRed = Color(0xFFFF3333)

@OptIn(ExperimentalMaterial3Api::class, ExperimentalFoundationApi::class)
@Composable
fun MainScreen(
    onItemClick: (NavKey) -> Unit,
    modifier: Modifier = Modifier,
    viewModel: MainScreenViewModel = viewModel()
) {
    val sessions by viewModel.sessions.collectAsStateWithLifecycle()
    val pagerState = rememberPagerState(pageCount = { sessions.size })

    val context = androidx.compose.ui.platform.LocalContext.current
    val versionName = remember {
        try {
            val packageInfo = context.packageManager.getPackageInfo(context.packageName, 0)
            packageInfo.versionName ?: ""
        } catch (e: Exception) { "" }
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = {
                    val currentPage = pagerState.currentPage
                    val currentSession = sessions.getOrNull(currentPage)
                    val titleText = if (currentSession != null && currentSession.connectionState is ConnectionState.Connected) {
                        "Connected: ${currentSession.host}"
                    } else {
                        "Cockpit IoT Client"
                    }
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Text(
                            text = titleText,
                            fontWeight = FontWeight.Bold,
                            color = TextPrimary
                        )
                        if (versionName.isNotEmpty()) {
                            Surface(
                                color = AccentPurple.copy(alpha = 0.2f),
                                border = BorderStroke(1.dp, AccentPurple.copy(alpha = 0.5f)),
                                shape = RoundedCornerShape(4.dp),
                                modifier = Modifier.padding(top = 2.dp)
                            ) {
                                Text(
                                    text = "v$versionName",
                                    color = AccentCyan,
                                    fontSize = 10.sp,
                                    fontWeight = FontWeight.Bold,
                                    modifier = Modifier.padding(horizontal = 4.dp, vertical = 2.dp)
                                )
                            }
                        }
                    }
                },
                actions = {
                    val currentPage = pagerState.currentPage
                    val currentSession = sessions.getOrNull(currentPage)
                    if (currentSession != null && currentSession.connectionState is ConnectionState.Connected) {
                        IconButton(onClick = { viewModel.disconnect(currentSession.id) }) {
                            Text("❌", color = NeonRed, fontSize = 16.sp, fontWeight = FontWeight.Bold)
                        }
                    }
                },
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = DeepBackground,
                    titleContentColor = TextPrimary
                )
            )
        },
        containerColor = DeepBackground
    ) { innerPadding ->
        Column(
            modifier = modifier
                .fillMaxSize()
                .padding(innerPadding)
        ) {
            // Horizontal viewpager for servers
            HorizontalPager(
                state = pagerState,
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth()
            ) { page ->
                val session = sessions[page]
                Box(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(horizontal = 16.dp)
                ) {
                    when (val state = session.connectionState) {
                        is ConnectionState.Idle -> {
                            // Pulsing central plus button screen
                            ServerPlusScreen(
                                session = session,
                                onAddClick = { viewModel.showAddDialog(session.id, true) }
                            )

                            // Glassmorphic Connection Dialog
                            if (session.showAddDialog) {
                                AddServerDialog(
                                    session = session,
                                    onDismiss = { viewModel.showAddDialog(session.id, false) },
                                    onConnect = { host, port, timeout ->
                                        viewModel.updateHost(session.id, host)
                                        viewModel.updatePort(session.id, port)
                                        viewModel.updateTimeout(session.id, timeout)
                                        viewModel.bootstrap(session.id)
                                    }
                                )
                            }
                        }
                        is ConnectionState.Error -> {
                            // Dedicated Error screen for failed connections
                            ServerErrorScreen(
                                session = session,
                                onRetryClick = { viewModel.bootstrap(session.id) },
                                onEditClick = { viewModel.showAddDialog(session.id, true) }
                            )

                            // Glassmorphic Connection Dialog
                            if (session.showAddDialog) {
                                AddServerDialog(
                                    session = session,
                                    onDismiss = { viewModel.showAddDialog(session.id, false) },
                                    onConnect = { host, port, timeout ->
                                        viewModel.updateHost(session.id, host)
                                        viewModel.updatePort(session.id, port)
                                        viewModel.updateTimeout(session.id, timeout)
                                        viewModel.bootstrap(session.id)
                                    }
                                )
                            }
                        }
                        is ConnectionState.Connecting -> {
                            // Loading state
                            Box(
                                modifier = Modifier.fillMaxSize(),
                                contentAlignment = Alignment.Center
                            ) {
                                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                                    CircularProgressIndicator(
                                        color = AccentCyan,
                                        modifier = Modifier.size(48.dp),
                                        strokeWidth = 4.dp
                                    )
                                    Spacer(modifier = Modifier.height(16.dp))
                                    Text(
                                        text = "Connecting to ${session.host}...",
                                        color = AccentCyan,
                                        fontWeight = FontWeight.SemiBold,
                                        fontSize = 16.sp
                                    )
                                }
                            }
                        }
                        is ConnectionState.Connected -> {
                            var activeGraphTransducer by remember { mutableStateOf<Transducer?>(null) }
                            var activeValuesTransducer by remember { mutableStateOf<Transducer?>(null) }
                            var configHistoryTransducer by remember { mutableStateOf<Transducer?>(null) }

                            SensorDashboardGrid(
                                transducers = session.transducers,
                                onSensorClick = { transducer ->
                                    viewModel.fetchSensorValue(session.id, transducer)
                                },
                                onSensorLongClick = { transducer ->
                                    if (transducer.isObserving) {
                                        activeGraphTransducer = transducer
                                    } else {
                                        configHistoryTransducer = transducer
                                    }
                                },
                                onStatsClick = { transducer ->
                                    viewModel.toggleStatsView(session.id, transducer)
                                },
                                onHourglassClick = { transducer ->
                                    activeValuesTransducer = transducer
                                }
                            )

                            activeGraphTransducer?.let { transducer ->
                                val liveTransducer = session.transducers.find { it.id == transducer.id && it.typeSid == transducer.typeSid } ?: transducer
                                TimeSeriesGraphDialog(
                                    transducer = liveTransducer,
                                    onDismiss = { activeGraphTransducer = null },
                                    onShowValues = {
                                        activeGraphTransducer = null
                                        activeValuesTransducer = liveTransducer
                                    }
                                )
                            }

                            activeValuesTransducer?.let { transducer ->
                                val liveTransducer = session.transducers.find { it.id == transducer.id && it.typeSid == transducer.typeSid } ?: transducer
                                TimeSeriesValuesDialog(
                                    transducer = liveTransducer,
                                    onDismiss = { activeValuesTransducer = null },
                                    onStopObservation = {
                                        viewModel.toggleTimeSeriesObservation(session.id, liveTransducer)
                                    },
                                    onShowGraph = {
                                        activeValuesTransducer = null
                                        activeGraphTransducer = liveTransducer
                                    }
                                )
                            }

                            configHistoryTransducer?.let { transducer ->
                                HistoryConfigDialog(
                                    transducer = transducer,
                                    onDismiss = { configHistoryTransducer = null },
                                    onSubmit = { step, maxSamples, encoding, checkInterval ->
                                        viewModel.toggleTimeSeriesObservation(
                                            sessionId = session.id,
                                            transducer = transducer,
                                            step = step,
                                            maxSamples = maxSamples,
                                            encoding = encoding,
                                            checkInterval = checkInterval
                                        )
                                        configHistoryTransducer = null
                                    }
                                )
                            }
                        }
                    }
                }
            }

            // Dot indicators showing pages count at the bottom
            if (sessions.size > 1) {
                Row(
                    horizontalArrangement = Arrangement.Center,
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(bottom = 16.dp)
                ) {
                    repeat(sessions.size) { i ->
                        val active = pagerState.currentPage == i
                        Box(
                            modifier = Modifier
                                .padding(horizontal = 4.dp)
                                .size(if (active) 8.dp else 6.dp)
                                .clip(RoundedCornerShape(50))
                                .background(if (active) AccentCyan else TextSecondary.copy(alpha = 0.5f))
                        )
                    }
                }
            }
        }
    }
}

@Composable
fun ServerPlusScreen(
    session: ServerSession,
    onAddClick: () -> Unit
) {
    val context = androidx.compose.ui.platform.LocalContext.current
    val versionName = remember {
        try {
            val packageInfo = context.packageManager.getPackageInfo(context.packageName, 0)
            packageInfo.versionName ?: ""
        } catch (e: Exception) { "" }
    }

    val infiniteTransition = rememberInfiniteTransition(label = "GlowAnimation")
    val pulseScale by infiniteTransition.animateFloat(
        initialValue = 1.0f,
        targetValue = 1.15f,
        animationSpec = infiniteRepeatable(
            animation = tween(1200, easing = LinearEasing),
            repeatMode = RepeatMode.Reverse
        ),
        label = "ScalePulse"
    )
    val pulseAlpha by infiniteTransition.animateFloat(
        initialValue = 0.8f,
        targetValue = 0.1f,
        animationSpec = infiniteRepeatable(
            animation = tween(1200, easing = LinearEasing),
            repeatMode = RepeatMode.Reverse
        ),
        label = "AlphaPulse"
    )

    Box(
        modifier = Modifier.fillMaxSize(),
        contentAlignment = Alignment.Center
    ) {
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center
        ) {
            Box(
                contentAlignment = Alignment.Center,
                modifier = Modifier.size(160.dp)
            ) {
                // Pulsing outer glow ring
                Box(
                    modifier = Modifier
                        .size(100.dp)
                        .scale(pulseScale)
                        .border(
                            width = 4.dp,
                            color = AccentCyan.copy(alpha = pulseAlpha),
                            shape = RoundedCornerShape(50)
                        )
                )

                // Main glowing central plus button
                Box(
                    modifier = Modifier
                        .size(100.dp)
                        .clip(RoundedCornerShape(50))
                        .background(CardBackground)
                        .border(
                            2.dp,
                            Brush.horizontalGradient(listOf(AccentCyan, AccentPurple)),
                            RoundedCornerShape(50)
                        )
                        .clickable(onClick = onAddClick),
                    contentAlignment = Alignment.Center
                ) {
                    Text(
                        text = "+",
                        color = AccentCyan,
                        fontSize = 48.sp,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier.offset(y = (-3).dp) // visual adjustment
                    )
                }
            }

            Spacer(modifier = Modifier.height(16.dp))
            Text(
                text = "Add CoAP Server",
                color = TextPrimary,
                fontWeight = FontWeight.Bold,
                fontSize = 18.sp
            )
            Text(
                text = "Tap + to monitor a machine",
                color = TextSecondary,
                fontSize = 14.sp,
                modifier = Modifier.padding(top = 4.dp)
            )
        }

        if (versionName.isNotEmpty()) {
            val buildTime = com.example.cockpit.BuildConfig.BUILD_TIME
            Column(
                horizontalAlignment = Alignment.CenterHorizontally,
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .padding(bottom = 24.dp)
            ) {
                Text(
                    text = "Version $versionName",
                    color = TextSecondary.copy(alpha = 0.6f),
                    fontSize = 12.sp,
                    fontWeight = FontWeight.Bold
                )
                if (buildTime.isNotEmpty()) {
                    Spacer(modifier = Modifier.height(2.dp))
                    Text(
                        text = "Build: $buildTime",
                        color = TextSecondary.copy(alpha = 0.4f),
                        fontSize = 10.sp,
                        fontWeight = FontWeight.Medium
                    )
                }
            }
        }
    }
}

@Composable
fun HistoryConfigDialog(
    transducer: Transducer,
    onDismiss: () -> Unit,
    onSubmit: (Long, Long, Long, Long) -> Unit
) {
    var step by remember { mutableStateOf("120000") }
    var maxSamples by remember { mutableStateOf("10") }
    var checkInterval by remember { mutableStateOf("10") }
    var encodingDelta by remember { mutableStateOf(true) } // true = delta (1), false = plain (0)

    AlertDialog(
        onDismissRequest = onDismiss,
        title = {
            Text(
                text = "Configure History - ${transducer.typeName}",
                color = TextPrimary,
                fontWeight = FontWeight.Bold,
                fontSize = 18.sp
            )
        },
        text = {
            Column(
                verticalArrangement = Arrangement.spacedBy(12.dp),
                modifier = Modifier.padding(top = 8.dp)
            ) {
                OutlinedTextField(
                    value = step,
                    onValueChange = { step = it },
                    label = { Text("Step (milliseconds)", color = TextSecondary) },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedTextColor = TextPrimary,
                        unfocusedTextColor = TextPrimary,
                        focusedBorderColor = AccentCyan,
                        unfocusedBorderColor = BorderColor,
                        focusedContainerColor = DeepBackground,
                        unfocusedContainerColor = DeepBackground
                    ),
                    modifier = Modifier.fillMaxWidth()
                )

                OutlinedTextField(
                    value = maxSamples,
                    onValueChange = { maxSamples = it },
                    label = { Text("Max Samples", color = TextSecondary) },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedTextColor = TextPrimary,
                        unfocusedTextColor = TextPrimary,
                        focusedBorderColor = AccentCyan,
                        unfocusedBorderColor = BorderColor,
                        focusedContainerColor = DeepBackground,
                        unfocusedContainerColor = DeepBackground
                    ),
                    modifier = Modifier.fillMaxWidth()
                )

                OutlinedTextField(
                    value = checkInterval,
                    onValueChange = { checkInterval = it },
                    label = { Text("Check Interval (messages)", color = TextSecondary) },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedTextColor = TextPrimary,
                        unfocusedTextColor = TextPrimary,
                        focusedBorderColor = AccentCyan,
                        unfocusedBorderColor = BorderColor,
                        focusedContainerColor = DeepBackground,
                        unfocusedContainerColor = DeepBackground
                    ),
                    modifier = Modifier.fillMaxWidth()
                )

                Text(
                    text = "Encoding Mode",
                    color = TextSecondary,
                    fontSize = 12.sp,
                    fontWeight = FontWeight.Bold
                )

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Box(
                        modifier = Modifier
                            .weight(1f)
                            .clip(RoundedCornerShape(8.dp))
                            .background(if (encodingDelta) AccentCyan.copy(alpha = 0.2f) else DeepBackground)
                            .border(
                                1.dp,
                                if (encodingDelta) AccentCyan else BorderColor,
                                RoundedCornerShape(8.dp)
                            )
                            .clickable { encodingDelta = true }
                            .padding(vertical = 10.dp),
                        contentAlignment = Alignment.Center
                    ) {
                        Text(
                            text = "Encoded Delta",
                            color = if (encodingDelta) AccentCyan else TextSecondary,
                            fontWeight = FontWeight.Bold,
                            fontSize = 13.sp
                        )
                    }

                    Box(
                        modifier = Modifier
                            .weight(1f)
                            .clip(RoundedCornerShape(8.dp))
                            .background(if (!encodingDelta) AccentCyan.copy(alpha = 0.2f) else DeepBackground)
                            .border(
                                1.dp,
                                if (!encodingDelta) AccentCyan else BorderColor,
                                RoundedCornerShape(8.dp)
                            )
                            .clickable { encodingDelta = false }
                            .padding(vertical = 10.dp),
                        contentAlignment = Alignment.Center
                    ) {
                        Text(
                            text = "Plain (Raw)",
                            color = if (!encodingDelta) AccentCyan else TextSecondary,
                            fontWeight = FontWeight.Bold,
                            fontSize = 13.sp
                        )
                    }
                }
            }
        },
        confirmButton = {
            Button(
                onClick = {
                    val sVal = step.toLongOrNull() ?: 120000L
                    val mVal = maxSamples.toLongOrNull() ?: 10L
                    val cVal = checkInterval.toLongOrNull() ?: 10L
                    val eVal = if (encodingDelta) 1L else 0L
                    onSubmit(sVal, mVal, eVal, cVal)
                },
                colors = ButtonDefaults.buttonColors(containerColor = AccentPurple),
                shape = RoundedCornerShape(8.dp)
            ) {
                Text("Start Observation", fontWeight = FontWeight.Bold, color = TextPrimary)
            }
        },
        dismissButton = {
            Button(
                onClick = onDismiss,
                colors = ButtonDefaults.buttonColors(containerColor = DeepBackground),
                shape = RoundedCornerShape(8.dp),
                border = BorderStroke(1.dp, BorderColor)
            ) {
                Text("Cancel", fontWeight = FontWeight.Bold, color = TextSecondary)
            }
        },
        containerColor = CardBackground,
        shape = RoundedCornerShape(16.dp),
        modifier = Modifier.border(1.dp, BorderColor, RoundedCornerShape(16.dp))
    )
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AddServerDialog(
    session: ServerSession,
    onDismiss: () -> Unit,
    onConnect: (String, String, String) -> Unit
) {
    var host by remember { mutableStateOf(session.host) }
    var port by remember { mutableStateOf(session.port?.toString() ?: "5683") }
    var timeout by remember { mutableStateOf(session.timeout.toString()) }

    val context = androidx.compose.ui.platform.LocalContext.current
    val resolvedSid = remember {
        com.example.cockpit.util.CoreconfHelper.getBootstrapSid(context)
    }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = {
            Text(
                text = "Connect to Machine",
                color = TextPrimary,
                fontWeight = FontWeight.Bold,
                fontSize = 18.sp
            )
        },
        text = {
            Column(
                verticalArrangement = Arrangement.spacedBy(12.dp),
                modifier = Modifier.padding(top = 8.dp)
            ) {

                OutlinedTextField(
                    value = host,
                    onValueChange = { host = it },
                    label = { Text("Server IP or Domain name", color = TextSecondary) },
                    singleLine = true,
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedTextColor = TextPrimary,
                        unfocusedTextColor = TextPrimary,
                        focusedBorderColor = AccentCyan,
                        unfocusedBorderColor = BorderColor,
                        focusedContainerColor = DeepBackground,
                        unfocusedContainerColor = DeepBackground
                    ),
                    modifier = Modifier.fillMaxWidth()
                )

                OutlinedTextField(
                    value = port,
                    onValueChange = { port = it },
                    label = { Text("Port", color = TextSecondary) },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedTextColor = TextPrimary,
                        unfocusedTextColor = TextPrimary,
                        focusedBorderColor = AccentCyan,
                        unfocusedBorderColor = BorderColor,
                        focusedContainerColor = DeepBackground,
                        unfocusedContainerColor = DeepBackground
                    ),
                    modifier = Modifier.fillMaxWidth()
                )

                OutlinedTextField(
                    value = timeout,
                    onValueChange = { timeout = it },
                    label = { Text("Timeout (seconds)", color = TextSecondary) },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedTextColor = TextPrimary,
                        unfocusedTextColor = TextPrimary,
                        focusedBorderColor = AccentCyan,
                        unfocusedBorderColor = BorderColor,
                        focusedContainerColor = DeepBackground,
                        unfocusedContainerColor = DeepBackground
                    ),
                    modifier = Modifier.fillMaxWidth()
                )
            }
        },
        confirmButton = {
            Button(
                onClick = { onConnect(host, port, timeout) },
                colors = ButtonDefaults.buttonColors(containerColor = AccentPurple),
                shape = RoundedCornerShape(8.dp),
                modifier = Modifier.border(
                    width = 1.dp,
                    brush = Brush.horizontalGradient(listOf(AccentCyan, AccentPurple)),
                    shape = RoundedCornerShape(8.dp)
                )
            ) {
                Text("Connect", fontWeight = FontWeight.Bold, color = TextPrimary)
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("Cancel", color = TextSecondary)
            }
        },
        containerColor = CardBackground,
        shape = RoundedCornerShape(16.dp),
        modifier = Modifier.border(1.dp, BorderColor, RoundedCornerShape(16.dp))
    )
}

@Composable
fun SensorDashboardGrid(
    transducers: List<Transducer>,
    onSensorClick: (Transducer) -> Unit,
    onSensorLongClick: (Transducer) -> Unit,
    onStatsClick: (Transducer) -> Unit,
    onHourglassClick: (Transducer) -> Unit
) {
    if (transducers.isEmpty()) {
        Box(
            modifier = Modifier.fillMaxSize(),
            contentAlignment = Alignment.Center
        ) {
            Text("No transducers discovered on this server.", color = TextSecondary)
        }
    } else {
        LazyVerticalGrid(
            columns = GridCells.Adaptive(minSize = 160.dp),
            modifier = Modifier.fillMaxSize(),
            verticalArrangement = Arrangement.spacedBy(12.dp),
            horizontalArrangement = Arrangement.spacedBy(12.dp),
            contentPadding = PaddingValues(top = 16.dp, bottom = 24.dp)
        ) {
            items(transducers, key = { "${it.typeSid}-${it.id}" }) { transducer ->
                SensorCard(
                    transducer = transducer,
                    onClick = { onSensorClick(transducer) },
                    onLongClick = { onSensorLongClick(transducer) },
                    onStatsClick = { onStatsClick(transducer) },
                    onHourglassClick = { onHourglassClick(transducer) }
                )
            }
        }
    }
}

@Composable
fun SensorCard(
    transducer: Transducer,
    onClick: () -> Unit,
    onLongClick: () -> Unit,
    onStatsClick: () -> Unit,
    onHourglassClick: () -> Unit
) {
    val interactionSource = remember { MutableInteractionSource() }
    val isPressed by interactionSource.collectIsPressedAsState()

    val scale by animateFloatAsState(
        targetValue = if (isPressed) 0.95f else 1.0f,
        label = "PressScaleAnimation"
    )

    Card(
        colors = CardDefaults.cardColors(
            containerColor = CardBackground
        ),
        modifier = Modifier
            .fillMaxWidth()
            .height(160.dp)
            .scale(scale)
            .border(1.dp, BorderColor, RoundedCornerShape(12.dp))
            .shadow(4.dp, RoundedCornerShape(12.dp))
            .clip(RoundedCornerShape(12.dp))
            .combinedClickable(
                interactionSource = interactionSource,
                indication = LocalIndication.current,
                onClick = onClick,
                onLongClick = onLongClick
            )
    ) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(12.dp),
            verticalArrangement = Arrangement.SpaceBetween,
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            // Header: Sensor Name & ID
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Text(
                    text = transducer.typeName,
                    color = TextPrimary,
                    fontWeight = FontWeight.Bold,
                    fontSize = 14.sp,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    textAlign = TextAlign.Center
                )
                Text(
                    text = "ID: #${transducer.id} | SID: ${transducer.typeSid}",
                    color = TextSecondary,
                    fontSize = 10.sp,
                    fontWeight = FontWeight.SemiBold
                )
            }

            // Value or Stats Display
            Box(
                modifier = Modifier.weight(1f),
                contentAlignment = Alignment.Center
            ) {
                if (transducer.isLoading || transducer.isStatsLoading) {
                    CircularProgressIndicator(
                        color = AccentCyan,
                        modifier = Modifier.size(24.dp),
                        strokeWidth = 2.dp
                    )
                } else if (transducer.showStats) {
                    val stats = transducer.statistics
                    if (stats != null) {
                        Column(
                            verticalArrangement = Arrangement.spacedBy(3.dp),
                            modifier = Modifier.fillMaxWidth().padding(horizontal = 4.dp)
                        ) {
                            val format = "%.${transducer.precision}f"
                            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                MiniStatLabel("Min", String.format(format, stats["min"] ?: 0.0))
                                MiniStatLabel("Max", String.format(format, stats["max"] ?: 0.0))
                            }
                            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                MiniStatLabel("Mean", String.format(format, stats["mean"] ?: 0.0))
                                MiniStatLabel("Med", String.format(format, stats["median"] ?: 0.0))
                            }
                            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                MiniStatLabel("σ", String.format(format, stats["stdev"] ?: 0.0))
                                MiniStatLabel("N", String.format("%.0f", stats["sampleCount"] ?: 0.0))
                            }
                        }
                    } else {
                        Text("No stats available", color = TextSecondary, fontSize = 11.sp)
                    }
                } else {
                    val valueText = if (transducer.value != null) {
                        String.format("%.${transducer.precision}f", transducer.value)
                    } else {
                        when (transducer.precision) {
                            1 -> "--.-"
                            2 -> "-.--"
                            3 -> ".---"
                            else -> "---"
                        }
                    }
                    Text(
                        text = "$valueText ${transducer.unit}",
                        color = if (transducer.value != null) AccentCyan else TextSecondary,
                        fontSize = 18.sp,
                        fontWeight = FontWeight.ExtraBold,
                        textAlign = TextAlign.Center
                    )
                }
            }

            // Bottom Action Bar
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                IconButton(
                    onClick = onStatsClick,
                    modifier = Modifier
                        .size(24.dp)
                        .background(if (transducer.showStats) AccentCyan.copy(alpha = 0.15f) else Color.Transparent, RoundedCornerShape(4.dp))
                        .border(if (transducer.showStats) 0.5.dp else 0.dp, if (transducer.showStats) AccentCyan.copy(alpha = 0.5f) else Color.Transparent, RoundedCornerShape(4.dp))
                ) {
                    Text(
                        text = "📊",
                        fontSize = 12.sp
                    )
                }

                Text(
                    text = if (transducer.isObserving) {
                        val count = transducer.timeSeries.size
                        if (count == 1) "1 sample" else "$count samples"
                    } else "Hold to Observe",
                    color = if (transducer.isObserving) AccentCyan else TextSecondary,
                    fontSize = 9.sp,
                    fontWeight = FontWeight.Medium
                )

                if (transducer.isObserving) {
                    val infiniteTransition = rememberInfiniteTransition(label = "HourglassTransition")
                    val rotation by infiniteTransition.animateFloat(
                        initialValue = 0f,
                        targetValue = 360f,
                        animationSpec = infiniteRepeatable(
                            animation = tween(2500, easing = LinearEasing),
                            repeatMode = RepeatMode.Restart
                        ),
                        label = "HourglassRotation"
                    )

                    IconButton(
                        onClick = onHourglassClick,
                        modifier = Modifier
                            .size(24.dp)
                            .scale(1.1f)
                    ) {
                        Text(
                            text = "⏳",
                            fontSize = 13.sp,
                            modifier = Modifier.graphicsLayer(rotationZ = rotation)
                        )
                    }
                } else {
                    Spacer(modifier = Modifier.width(24.dp))
                }
            }
        }
    }
}

@Composable
fun MiniStatLabel(label: String, value: String) {
    Row(
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(4.dp)
    ) {
        Text(text = "$label:", color = TextSecondary, fontSize = 9.sp, fontWeight = FontWeight.SemiBold)
        Text(text = value, color = AccentCyan, fontSize = 9.sp, fontWeight = FontWeight.Bold)
    }
}

@Composable
fun TimeSeriesGraphDialog(
    transducer: Transducer,
    onDismiss: () -> Unit,
    onShowValues: () -> Unit
) {
    val points = transducer.timeSeries
    val totalCount = points.size

    // Configuration of visible points window (Zoom State)
    var visiblePointsCount by remember { mutableStateOf(50) }
    val activeCount = minOf(visiblePointsCount, totalCount)

    // State for scroll index (starting point of visible window)
    var startIndex by remember(totalCount, activeCount) {
        mutableStateOf(maxOf(0, totalCount - activeCount))
    }

    // Real-time ticking state to drive animations and shift the timeline in real time
    var tick by remember { mutableStateOf(System.currentTimeMillis()) }
    LaunchedEffect(key1 = transducer.isObserving) {
        if (transducer.isObserving) {
            while (true) {
                kotlinx.coroutines.delay(1000L)
                tick = System.currentTimeMillis()
            }
        }
    }

    val density = androidx.compose.ui.platform.LocalDensity.current
    val paddingLeftPx = with(density) { 40.dp.toPx() }
    val paddingRightPx = with(density) { 10.dp.toPx() }

    // Dynamic Step and Gap Estimation
    val expectedStep = remember(points) {
        if (points.size < 2) 60000L
        else {
            val gaps = points.zipWithNext { a, b -> b.timestamp - a.timestamp }.filter { it > 0 }
            if (gaps.isEmpty()) 60000L
            else {
                val sortedGaps = gaps.sorted()
                sortedGaps[sortedGaps.size / 2]
            }
        }
    }
    val gapThreshold = expectedStep * 2.5

    // Segmentation Helper
    fun segmentPoints(pts: List<TimeSeriesPoint>, threshold: Double): List<List<TimeSeriesPoint>> {
        if (pts.isEmpty()) return emptyList()
        val segments = mutableListOf<List<TimeSeriesPoint>>()
        var currentSegment = mutableListOf<TimeSeriesPoint>()
        pts.forEachIndexed { idx, pt ->
            if (idx == 0) {
                currentSegment.add(pt)
            } else {
                val prev = pts[idx - 1]
                if (pt.timestamp - prev.timestamp > threshold) {
                    segments.add(currentSegment)
                    currentSegment = mutableListOf()
                }
                currentSegment.add(pt)
            }
        }
        if (currentSegment.isNotEmpty()) {
            segments.add(currentSegment)
        }
        return segments
    }

    // Day boundaries calculation
    data class DayInterval(val startTime: Long, val endTime: Long, val dayDiff: Int)

    fun getDayIntervals(minTime: Long, maxTime: Long): List<DayInterval> {
        val intervals = mutableListOf<DayInterval>()
        val cal = java.util.Calendar.getInstance()
        val todayStart = cal.apply {
            set(java.util.Calendar.HOUR_OF_DAY, 0)
            set(java.util.Calendar.MINUTE, 0)
            set(java.util.Calendar.SECOND, 0)
            set(java.util.Calendar.MILLISECOND, 0)
        }.timeInMillis
        
        var current = minTime
        while (current < maxTime) {
            cal.timeInMillis = current
            cal.set(java.util.Calendar.HOUR_OF_DAY, 0)
            cal.set(java.util.Calendar.MINUTE, 0)
            cal.set(java.util.Calendar.SECOND, 0)
            cal.set(java.util.Calendar.MILLISECOND, 0)
            val dayStart = cal.timeInMillis
            
            cal.add(java.util.Calendar.DAY_OF_YEAR, 1)
            val nextDayStart = cal.timeInMillis
            
            val segmentEnd = minOf(nextDayStart, maxTime)
            val diffMs = todayStart - dayStart
            val dayDiff = Math.round(diffMs.toDouble() / (24 * 3600 * 1000)).toInt()
            
            intervals.add(DayInterval(current, segmentEnd, dayDiff))
            current = segmentEnd
        }
        return intervals
    }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = {
            Column {
                Text(
                    text = "${transducer.typeName} - History Graph",
                    color = TextPrimary,
                    fontWeight = FontWeight.Bold,
                    fontSize = 18.sp
                )
                Text(
                    text = "Observe Active ⏳ | N: $totalCount ${if (totalCount == 1) "point" else "points"}",
                    color = AccentCyan,
                    fontSize = 11.sp,
                    fontWeight = FontWeight.SemiBold
                )
            }
        },
        text = {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(340.dp), // Increased to accommodate zoom chips and gap graphs
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center
            ) {
                if (points.isEmpty()) {
                    CircularProgressIndicator(color = AccentCyan, modifier = Modifier.size(36.dp))
                    Spacer(modifier = Modifier.height(12.dp))
                    Text(
                        text = "Waiting for first CoAP Observe notification...",
                        color = TextSecondary,
                        fontSize = 13.sp,
                        textAlign = TextAlign.Center
                    )
                } else {
                    Spacer(modifier = Modifier.height(3.dp))

                    // 1. ZOOM SELECTOR ROW
                    Row(
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier.padding(bottom = 6.dp)
                    ) {
                        Text("Zoom:", color = TextSecondary, fontSize = 9.sp, fontWeight = FontWeight.Bold)
                        listOf(25, 100, 250, totalCount).forEach { count ->
                            val isSelected = visiblePointsCount == count
                            val label = if (count == totalCount) "Tout" else "$count pts"
                            androidx.compose.material3.SuggestionChip(
                                onClick = {
                                    visiblePointsCount = count
                                },
                                label = { Text(label, fontSize = 8.sp, fontWeight = FontWeight.Bold) },
                                colors = androidx.compose.material3.SuggestionChipDefaults.suggestionChipColors(
                                    containerColor = if (isSelected) AccentCyan.copy(alpha = 0.2f) else Color.Transparent,
                                    labelColor = if (isSelected) AccentCyan else TextSecondary
                                ),
                                border = BorderStroke(
                                    width = 1.dp,
                                    color = if (isSelected) AccentCyan else BorderColor.copy(alpha = 0.5f)
                                )
                            )
                        }
                    }

                    // 2. FOCUS GRAPH (Large, detailed, zoom/scroll view)
                    Text(
                        text = "Scroll horizontal with finger 👈 👉",
                        color = TextSecondary,
                        fontSize = 9.sp,
                        fontWeight = FontWeight.Normal,
                        modifier = Modifier.padding(bottom = 2.dp)
                    )

                    val visiblePoints = remember(points, startIndex, activeCount) {
                        if (startIndex + activeCount <= points.size) {
                            points.subList(startIndex, startIndex + activeCount)
                        } else {
                            points.takeLast(activeCount)
                        }
                    }

                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(170.dp)
                            .border(1.dp, BorderColor, RoundedCornerShape(8.dp))
                            .background(DeepBackground.copy(alpha = 0.5f))
                            .padding(8.dp)
                    ) {
                        val textMeasurer = rememberTextMeasurer()
                        var dragAccumulator by remember { mutableStateOf(0f) }

                        androidx.compose.foundation.Canvas(
                            modifier = Modifier
                                .fillMaxSize()
                                .pointerInput(points.size, activeCount) {
                                    detectDragGestures(
                                        onDragStart = { dragAccumulator = 0f },
                                        onDrag = { change, dragAmount ->
                                            change.consume()
                                            dragAccumulator += dragAmount.x
                                            val chartWidth = size.width.toFloat() - paddingLeftPx - paddingRightPx
                                            val pointWidth = chartWidth / maxOf(1, activeCount - 1).toFloat()
                                            if (Math.abs(dragAccumulator) >= pointWidth) {
                                                val shift = (dragAccumulator / pointWidth).toInt()
                                                var newIndex = startIndex - shift
                                                newIndex = newIndex.coerceIn(0, maxOf(0, points.size - activeCount))
                                                if (newIndex != startIndex) {
                                                    startIndex = newIndex
                                                    dragAccumulator -= shift * pointWidth
                                                }
                                            }
                                        }
                                    )
                                }
                        ) {
                            if (visiblePoints.isNotEmpty()) {
                                // Slide the timeline right edge to the current real-time tick if we are looking at the latest data
                                val isLatest = startIndex >= maxOf(0, points.size - activeCount)
                                val maxTimeRaw = if (isLatest && transducer.isObserving) tick else (visiblePoints.lastOrNull()?.timestamp ?: tick)
                                val minTime = maxTimeRaw - activeCount * expectedStep
                                val maxTime = maxTimeRaw
                                val timeRange = (maxTime - minTime).toFloat()

                                // Only calculate min/max values for points actually falling in the visible time window
                                val pointsInWindow = visiblePoints.filter { it.timestamp in minTime..maxTime }
                                val minValRaw = if (pointsInWindow.isNotEmpty()) {
                                    pointsInWindow.minOf { it.value }.toFloat()
                                } else {
                                    (visiblePoints.lastOrNull()?.value?.toFloat() ?: 0f) - 1f
                                }
                                val maxValRaw = if (pointsInWindow.isNotEmpty()) {
                                    pointsInWindow.maxOf { it.value }.toFloat()
                                } else {
                                    (visiblePoints.lastOrNull()?.value?.toFloat() ?: 0f) + 1f
                                }

                                val (minVal, maxVal, valRange) = if (maxValRaw > minValRaw) {
                                    Triple(minValRaw, maxValRaw, maxValRaw - minValRaw)
                                } else {
                                    val span = if (minValRaw != 0f) Math.abs(minValRaw) * 0.2f else 1f
                                    Triple(minValRaw - span, minValRaw + span, span * 2f)
                                }

                                val labelPaddingLeft = 40.dp.toPx()
                                val labelPaddingBottom = 20.dp.toPx()
                                val chartWidth = size.width - labelPaddingLeft - 10.dp.toPx()
                                val chartHeight = size.height - labelPaddingBottom - 10.dp.toPx()
                                val chartLeft = labelPaddingLeft
                                val chartTop = 10.dp.toPx()

                                // A. Draw Y-axis grid lines & labels (3 rows)
                                val gridLineCount = 3
                                for (i in 0 until gridLineCount) {
                                    val ratio = i.toFloat() / (gridLineCount - 1)
                                    val y = chartTop + chartHeight * (1f - ratio)

                                    drawLine(
                                        color = BorderColor.copy(alpha = 0.3f),
                                        start = Offset(chartLeft, y),
                                        end = Offset(chartLeft + chartWidth, y),
                                        strokeWidth = 1.dp.toPx()
                                    )

                                    val labelVal = minVal + ratio * valRange
                                    val labelText = String.format("%.${transducer.precision}f", labelVal)
                                    drawText(
                                        textMeasurer = textMeasurer,
                                        text = labelText,
                                        style = androidx.compose.ui.text.TextStyle(
                                            color = TextSecondary,
                                            fontSize = 9.sp,
                                            fontWeight = FontWeight.Medium
                                        ),
                                        topLeft = Offset(2.dp.toPx(), y - 7.dp.toPx())
                                    )
                                }

                                // B. Draw X-axis grid lines & labels (2 columns)
                                val gridColCount = 2
                                val sdf = java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault())
                                for (i in 0 until gridColCount) {
                                    val ratio = i.toFloat() / (gridColCount - 1)
                                    val x = chartLeft + chartWidth * ratio

                                    drawLine(
                                        color = BorderColor.copy(alpha = 0.3f),
                                        start = Offset(x, chartTop),
                                        end = Offset(x, chartTop + chartHeight),
                                        strokeWidth = 1.dp.toPx()
                                    )

                                    val labelTime = minTime + (ratio * timeRange).toLong()
                                    val labelText = sdf.format(java.util.Date(labelTime))
                                    val textLayoutResult = textMeasurer.measure(
                                        text = labelText,
                                        style = androidx.compose.ui.text.TextStyle(
                                            color = TextSecondary,
                                            fontSize = 8.sp,
                                            fontWeight = FontWeight.Medium
                                        )
                                    )
                                    val textWidth = textLayoutResult.size.width
                                    val textX = if (i == 0) x else if (i == gridColCount - 1) x - textWidth else x - textWidth / 2
                                    drawText(
                                        textLayoutResult = textLayoutResult,
                                        topLeft = Offset(textX, chartTop + chartHeight + 4.dp.toPx())
                                    )
                                }

                                // CLIP DRAWING to chart bounds to prevent overlapping labels
                                drawContext.canvas.save()
                                drawContext.canvas.clipRect(
                                    left = chartLeft,
                                    top = chartTop,
                                    right = chartLeft + chartWidth,
                                    bottom = chartTop + chartHeight
                                )

                                // C. Draw Day Background Shading & Midnight lines
                                val dayIntervals = getDayIntervals(minTime, maxTime)
                                dayIntervals.forEach { interval ->
                                    val ratioStart = if (timeRange > 0) (interval.startTime - minTime).toFloat() / timeRange else 0f
                                    val ratioEnd = if (timeRange > 0) (interval.endTime - minTime).toFloat() / timeRange else 1f
                                    
                                    val xStart = chartLeft + ratioStart * chartWidth
                                    val xEnd = chartLeft + ratioEnd * chartWidth
                                    
                                    val color = when (interval.dayDiff) {
                                        0 -> Color(0x12FFFFFF)      // Today: subtle grey/white overlay (~7% opacity)
                                        1 -> Color(0x1F9D4EDD)      // Yesterday: Purple tint (~12% opacity)
                                        2 -> Color(0x1F00F0FF)      // 2 days ago: Cyan tint (~12% opacity)
                                        else -> Color(0x1FFF8F00)   // 3+ days ago: Orange/Warm tint (~12% opacity)
                                    }
                                    
                                    drawRect(
                                        color = color,
                                        topLeft = Offset(xStart, chartTop),
                                        size = androidx.compose.ui.geometry.Size(xEnd - xStart, chartHeight)
                                    )
                                    
                                    // Draw midnight transition line
                                    if (interval.endTime < maxTime) {
                                        drawLine(
                                            color = AccentPurple.copy(alpha = 0.8f),
                                            start = Offset(xEnd, chartTop),
                                            end = Offset(xEnd, chartTop + chartHeight),
                                            strokeWidth = 1.5.dp.toPx(),
                                            pathEffect = androidx.compose.ui.graphics.PathEffect.dashPathEffect(floatArrayOf(10f, 10f), 0f)
                                        )
                                        
                                        val sdfDate = java.text.SimpleDateFormat("MMM dd", java.util.Locale.getDefault())
                                        val dateStr = sdfDate.format(java.util.Date(interval.endTime))
                                        drawText(
                                            textMeasurer = textMeasurer,
                                            text = dateStr,
                                            style = androidx.compose.ui.text.TextStyle(
                                                color = AccentCyan,
                                                fontSize = 8.sp,
                                                fontWeight = FontWeight.Bold
                                            ),
                                            topLeft = Offset(xEnd + 4.dp.toPx(), chartTop + 6.dp.toPx())
                                        )
                                    }
                                }

                                // D. Draw Focus chart path with segment splitting (No lines on gaps)
                                val focusSegments = segmentPoints(visiblePoints, gapThreshold.toDouble())
                                focusSegments.forEach { segment ->
                                    if (segment.size >= 2) {
                                        val path = Path()
                                        val fillPath = Path()

                                        segment.forEachIndexed { idx, point ->
                                            val ratioX = if (timeRange > 0) (point.timestamp - minTime).toFloat() / timeRange else 0f
                                            val ratioY = if (valRange > 0) (point.value.toFloat() - minVal) / valRange else 0.5f

                                            val x = chartLeft + ratioX * chartWidth
                                            val y = chartTop + chartHeight * (1f - ratioY)

                                            if (idx == 0) {
                                                path.moveTo(x, y)
                                                fillPath.moveTo(x, chartTop + chartHeight)
                                                fillPath.lineTo(x, y)
                                            } else {
                                                path.lineTo(x, y)
                                                fillPath.lineTo(x, y)
                                            }
                                            if (idx == segment.lastIndex) {
                                                fillPath.lineTo(x, chartTop + chartHeight)
                                                fillPath.close()
                                            }
                                        }

                                        drawPath(
                                            path = fillPath,
                                            brush = Brush.verticalGradient(
                                                colors = listOf(AccentCyan.copy(alpha = 0.3f), Color.Transparent)
                                            )
                                        )

                                        drawPath(
                                            path = path,
                                            color = AccentCyan,
                                            style = Stroke(
                                                width = 2.5.dp.toPx(),
                                                cap = androidx.compose.ui.graphics.StrokeCap.Round,
                                                join = androidx.compose.ui.graphics.StrokeJoin.Round
                                            )
                                        )
                                    }
                                }

                                // E. Draw indicator circles on Focus points
                                visiblePoints.forEach { point ->
                                    val ratioX = if (timeRange > 0) (point.timestamp - minTime).toFloat() / timeRange else 0f
                                    val ratioY = if (valRange > 0) (point.value.toFloat() - minVal) / valRange else 0.5f

                                    val x = chartLeft + ratioX * chartWidth
                                    val y = chartTop + chartHeight * (1f - ratioY)

                                    drawCircle(
                                        color = AccentCyan,
                                        radius = 3.5.dp.toPx(),
                                        center = Offset(x, y)
                                    )
                                    drawCircle(
                                        color = AccentPurple.copy(alpha = 0.6f),
                                        radius = 5.5.dp.toPx(),
                                        center = Offset(x, y),
                                        style = Stroke(width = 1.dp.toPx())
                                    )
                                }

                                drawContext.canvas.restore()
                            }
                        }
                    }

                    Spacer(modifier = Modifier.height(6.dp))

                    // 3. CONTEXT/OVERVIEW GRAPH (Small navigation bar showing complete session)
                    Text(
                        text = "Global Session Overview",
                        color = TextSecondary,
                        fontSize = 10.sp,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier.align(Alignment.Start).padding(start = 2.dp)
                    )

                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(45.dp)
                            .border(1.dp, BorderColor.copy(alpha = 0.6f), RoundedCornerShape(4.dp))
                            .background(DeepBackground.copy(alpha = 0.3f))
                    ) {
                        androidx.compose.foundation.Canvas(modifier = Modifier.fillMaxSize()) {
                            if (points.size >= 2) {
                                val minTimeGlobal = points.first().timestamp
                                val maxTimeGlobal = if (transducer.isObserving) tick else points.last().timestamp
                                val timeRangeGlobal = (maxTimeGlobal - minTimeGlobal).toFloat()

                                val minValGlobal = points.minOf { it.value }.toFloat()
                                val maxValGlobal = points.maxOf { it.value }.toFloat()
                                val valRangeGlobal = if (maxValGlobal > minValGlobal) maxValGlobal - minValGlobal else 1f

                                val overviewWidth = size.width
                                val overviewHeight = size.height

                                // Draw discrete vertical dashed lines at midnight (day changes)
                                val globalDayIntervals = getDayIntervals(minTimeGlobal, maxTimeGlobal)
                                globalDayIntervals.forEach { interval ->
                                    if (interval.endTime < maxTimeGlobal) {
                                        val ratioX = if (timeRangeGlobal > 0) (interval.endTime - minTimeGlobal).toFloat() / timeRangeGlobal else 0f
                                        val x = ratioX * overviewWidth
                                        drawLine(
                                            color = AccentPurple.copy(alpha = 0.6f),
                                            start = Offset(x, 0f),
                                            end = Offset(x, overviewHeight),
                                            strokeWidth = 1.2.dp.toPx(),
                                            pathEffect = androidx.compose.ui.graphics.PathEffect.dashPathEffect(floatArrayOf(6f, 6f), 0f)
                                        )
                                    }
                                }

                                // Draw complete thin global line with segment splitting on gaps
                                val globalSegments = segmentPoints(points, gapThreshold.toDouble())
                                globalSegments.forEach { segment ->
                                    if (segment.size >= 2) {
                                        val globalPath = Path()
                                        segment.forEachIndexed { idx, point ->
                                            val ratioX = if (timeRangeGlobal > 0) (point.timestamp - minTimeGlobal).toFloat() / timeRangeGlobal else 0f
                                            val ratioY = (point.value.toFloat() - minValGlobal) / valRangeGlobal

                                            val x = ratioX * overviewWidth
                                            val y = 4.dp.toPx() + (overviewHeight - 8.dp.toPx()) * (1f - ratioY)

                                            if (idx == 0) {
                                                globalPath.moveTo(x, y)
                                            } else {
                                                globalPath.lineTo(x, y)
                                            }
                                        }

                                        drawPath(
                                            path = globalPath,
                                            color = AccentCyan.copy(alpha = 0.5f),
                                            style = Stroke(
                                                width = 1.dp.toPx(),
                                                cap = androidx.compose.ui.graphics.StrokeCap.Round,
                                                join = androidx.compose.ui.graphics.StrokeJoin.Round
                                            )
                                        )
                                    } else if (segment.size == 1) {
                                        val point = segment[0]
                                        val ratioX = if (timeRangeGlobal > 0) (point.timestamp - minTimeGlobal).toFloat() / timeRangeGlobal else 0f
                                        val ratioY = (point.value.toFloat() - minValGlobal) / valRangeGlobal
                                        val x = ratioX * overviewWidth
                                        val y = 4.dp.toPx() + (overviewHeight - 8.dp.toPx()) * (1f - ratioY)
                                        
                                        drawCircle(
                                            color = AccentCyan.copy(alpha = 0.5f),
                                            radius = 1.5.dp.toPx(),
                                            center = Offset(x, y)
                                        )
                                    }
                                }

                                // Draw translucent focus highlight rectangle (the time-based "viewfinder")
                                val isLatest = startIndex >= maxOf(0, points.size - activeCount)
                                val maxTimeRaw = if (isLatest && transducer.isObserving) tick else (visiblePoints.lastOrNull()?.timestamp ?: tick)
                                val minTime = maxTimeRaw - activeCount * expectedStep
                                val maxTime = maxTimeRaw

                                val startRatio = if (timeRangeGlobal > 0) ((minTime - minTimeGlobal).toFloat() / timeRangeGlobal).coerceIn(0f, 1f) else 0f
                                val endRatio = if (timeRangeGlobal > 0) ((maxTime - minTimeGlobal).toFloat() / timeRangeGlobal).coerceIn(0f, 1f) else 1f
                                val rectLeft = startRatio * overviewWidth
                                val rectWidth = (endRatio - startRatio) * overviewWidth

                                drawRect(
                                    color = AccentCyan.copy(alpha = 0.15f),
                                    topLeft = Offset(rectLeft, 0f),
                                    size = androidx.compose.ui.geometry.Size(rectWidth, overviewHeight)
                                )
                                drawRect(
                                    color = AccentCyan.copy(alpha = 0.7f),
                                    topLeft = Offset(rectLeft, 0f),
                                    size = androidx.compose.ui.geometry.Size(rectWidth, overviewHeight),
                                    style = Stroke(width = 1.dp.toPx())
                                )
                            }
                        }
                    }

                    Spacer(modifier = Modifier.height(8.dp))

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        val minV = points.minOf { it.value }
                        val maxV = points.maxOf { it.value }
                        val visibleMin = visiblePoints.minOfOrNull { it.value } ?: minV
                        val visibleMax = visiblePoints.maxOfOrNull { it.value } ?: maxV
                        Text(
                            text = String.format("Visible Range: %.${transducer.precision}f - %.${transducer.precision}f %s", visibleMin, visibleMax, transducer.unit),
                            color = TextSecondary,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.Medium
                        )
                        Text(
                            text = String.format("Session Max: %.${transducer.precision}f %s", maxV, transducer.unit),
                            color = AccentCyan,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.Bold
                        )
                    }
                }
            }
        },
        confirmButton = {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Button(
                    onClick = onShowValues,
                    colors = ButtonDefaults.buttonColors(containerColor = AccentCyan),
                    shape = RoundedCornerShape(8.dp)
                ) {
                    Text("Table", fontWeight = FontWeight.Bold, color = DeepBackground)
                }
                Button(
                    onClick = onDismiss,
                    colors = ButtonDefaults.buttonColors(containerColor = AccentPurple),
                    shape = RoundedCornerShape(8.dp)
                ) {
                    Text("Close", fontWeight = FontWeight.Bold, color = TextPrimary)
                }
            }
        },
        containerColor = CardBackground,
        shape = RoundedCornerShape(16.dp),
        modifier = Modifier.border(1.dp, BorderColor, RoundedCornerShape(16.dp))
    )
}

@Composable
fun TimeSeriesValuesDialog(
    transducer: Transducer,
    onDismiss: () -> Unit,
    onStopObservation: () -> Unit,
    onShowGraph: () -> Unit
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = {
            Column {
                Text(
                    text = "${transducer.typeName} - History Values",
                    color = TextPrimary,
                    fontWeight = FontWeight.Bold,
                    fontSize = 18.sp
                )
                val sampleCount = transducer.timeSeries.size
                Text(
                    text = "Observe Active ⏳ | N: $sampleCount ${if (sampleCount == 1) "sample" else "samples"}",
                    color = AccentCyan,
                    fontSize = 11.sp,
                    fontWeight = FontWeight.SemiBold
                )
            }
        },
        text = {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(300.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center
            ) {
                if (transducer.timeSeries.isEmpty()) {
                    CircularProgressIndicator(color = AccentCyan, modifier = Modifier.size(36.dp))
                    Spacer(modifier = Modifier.height(12.dp))
                    Text(
                        text = "Waiting for first CoAP Observe notification...",
                        color = TextSecondary,
                        fontSize = 13.sp,
                        textAlign = TextAlign.Center
                    )
                } else {
                    Spacer(modifier = Modifier.height(10.dp))
                    
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .background(CardBackground, RoundedCornerShape(topStart = 8.dp, topEnd = 8.dp))
                            .border(1.dp, BorderColor, RoundedCornerShape(topStart = 8.dp, topEnd = 8.dp))
                            .padding(horizontal = 6.dp, vertical = 4.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text(text = "Index & Time", color = TextSecondary, fontSize = 11.sp, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1.2f))
                        Text(text = "Raw CBOR", color = TextSecondary, fontSize = 11.sp, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1.0f), textAlign = TextAlign.Center)
                        Text(text = "Decoded Value", color = TextSecondary, fontSize = 11.sp, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1.2f), textAlign = TextAlign.End)
                    }

                    androidx.compose.foundation.lazy.LazyColumn(
                        modifier = Modifier
                            .fillMaxWidth()
                            .weight(1f)
                            .border(1.dp, BorderColor, RoundedCornerShape(bottomStart = 8.dp, bottomEnd = 8.dp))
                            .background(DeepBackground.copy(alpha = 0.5f))
                            .padding(horizontal = 4.dp, vertical = 4.dp),
                        verticalArrangement = Arrangement.spacedBy(2.dp)
                    ) {
                        val indexedPoints = transducer.timeSeries.mapIndexed { index, point -> Pair(index, point) }.reversed()
                        items(indexedPoints.size) { listIdx ->
                            val (cborIdx, point) = indexedPoints[listIdx]
                            val sdf = java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault())
                            val timeStr = sdf.format(java.util.Date(point.timestamp))
                            
                            val rawText = if (point.isReference) {
                                "Ref: ${point.rawDelta.toInt()}"
                            } else {
                                "Δ: ${if (point.rawDelta >= 0) "+" else ""}${point.rawDelta.toInt()}"
                            }

                            val badgeBg = if (point.isReference) AccentPurple.copy(alpha = 0.25f) else AccentCyan.copy(alpha = 0.15f)
                            val badgeBorder = if (point.isReference) AccentPurple else AccentCyan.copy(alpha = 0.5f)
                            val badgeText = if (point.isReference) AccentPurple else AccentCyan

                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .background(CardBackground.copy(alpha = 0.5f), RoundedCornerShape(6.dp))
                                    .border(0.5.dp, BorderColor, RoundedCornerShape(6.dp))
                                    .padding(horizontal = 6.dp, vertical = 3.dp),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Column(modifier = Modifier.weight(1.2f)) {
                                    Text(
                                        text = "[#$cborIdx] $timeStr",
                                        color = TextSecondary,
                                        fontSize = 10.sp,
                                        fontWeight = FontWeight.Medium
                                    )
                                }

                                Box(
                                    modifier = Modifier
                                        .weight(1.0f)
                                        .align(Alignment.CenterVertically),
                                    contentAlignment = Alignment.Center
                                ) {
                                    Text(
                                        text = rawText,
                                        color = badgeText,
                                        fontSize = 9.sp,
                                        fontWeight = FontWeight.Bold,
                                        modifier = Modifier
                                            .background(badgeBg, RoundedCornerShape(4.dp))
                                            .border(0.5.dp, badgeBorder, RoundedCornerShape(4.dp))
                                            .padding(horizontal = 4.dp, vertical = 1.dp),
                                        textAlign = TextAlign.Center
                                    )
                                }

                                Text(
                                    text = String.format("%.${transducer.precision}f %s", point.value, transducer.unit),
                                    color = TextPrimary,
                                    fontSize = 11.sp,
                                    fontWeight = FontWeight.Bold,
                                    modifier = Modifier.weight(1.2f),
                                    textAlign = TextAlign.End
                                )
                            }
                        }
                    }
                }
            }
        },
        confirmButton = {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Button(
                    onClick = {
                        onStopObservation()
                        onDismiss()
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = NeonRed.copy(alpha = 0.85f)),
                    shape = RoundedCornerShape(8.dp)
                ) {
                    Text("Stop", fontWeight = FontWeight.Bold, color = TextPrimary)
                }
                Button(
                    onClick = onShowGraph,
                    colors = ButtonDefaults.buttonColors(containerColor = AccentCyan),
                    shape = RoundedCornerShape(8.dp)
                ) {
                    Text("Graph", fontWeight = FontWeight.Bold, color = DeepBackground)
                }
                Button(
                    onClick = onDismiss,
                    colors = ButtonDefaults.buttonColors(containerColor = AccentPurple),
                    shape = RoundedCornerShape(8.dp)
                ) {
                    Text("Close", fontWeight = FontWeight.Bold, color = TextPrimary)
                }
            }
        },
        containerColor = CardBackground,
        shape = RoundedCornerShape(16.dp),
        modifier = Modifier.border(1.dp, BorderColor, RoundedCornerShape(16.dp))
    )
}

@Composable
fun ServerErrorScreen(
    session: ServerSession,
    onRetryClick: () -> Unit,
    onEditClick: () -> Unit
) {
    Column(
        modifier = Modifier.fillMaxSize(),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        // Red warning icon / indicator
        Box(
            contentAlignment = Alignment.Center,
            modifier = Modifier
                .size(80.dp)
                .clip(RoundedCornerShape(50))
                .background(CardBackground)
                .border(2.dp, NeonRed, RoundedCornerShape(50))
        ) {
            Text(
                text = "⚠",
                color = NeonRed,
                fontSize = 36.sp,
                fontWeight = FontWeight.Bold
            )
        }

        Spacer(modifier = Modifier.height(24.dp))

        Text(
            text = "Connection Failed",
            color = TextPrimary,
            fontWeight = FontWeight.Bold,
            fontSize = 22.sp
        )

        Spacer(modifier = Modifier.height(8.dp))

        // Show details about the attempted server
        Text(
            text = "Target: ${session.host}:${session.port ?: 5683} (Timeout: ${session.timeout}s)",
            color = TextSecondary,
            fontSize = 14.sp,
            fontWeight = FontWeight.Medium
        )

        Spacer(modifier = Modifier.height(20.dp))

        // Glassmorphic neon-bordered error card
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 8.dp)
                .clip(RoundedCornerShape(12.dp))
                .background(CardBackground)
                .border(1.dp, NeonRed.copy(alpha = 0.5f), RoundedCornerShape(12.dp))
                .padding(16.dp)
        ) {
            Column(
                horizontalAlignment = Alignment.CenterHorizontally,
                modifier = Modifier.fillMaxWidth()
            ) {
                Text(
                    text = "ERROR DETAILS",
                    color = NeonRed,
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = 1.5.sp
                )
                Spacer(modifier = Modifier.height(8.dp))
                val errorMsg = (session.connectionState as? ConnectionState.Error)?.message ?: "Unknown Error"
                Text(
                    text = errorMsg,
                    color = TextPrimary,
                    fontSize = 14.sp,
                    textAlign = TextAlign.Center,
                    fontWeight = FontWeight.Normal
                )
            }
        }

        Spacer(modifier = Modifier.height(32.dp))

        // Glowy primary action button: Retry
        Button(
            onClick = onRetryClick,
            colors = ButtonDefaults.buttonColors(containerColor = AccentPurple),
            shape = RoundedCornerShape(10.dp),
            modifier = Modifier
                .fillMaxWidth()
                .height(50.dp)
                .border(
                    width = 1.dp,
                    brush = Brush.horizontalGradient(listOf(AccentCyan, AccentPurple)),
                    shape = RoundedCornerShape(10.dp)
                )
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.Center
            ) {
                Text(
                    text = "↺",
                    color = TextPrimary,
                    fontSize = 18.sp,
                    fontWeight = FontWeight.Bold
                )
                Spacer(modifier = Modifier.width(8.dp))
                Text(
                    text = "Retry Connection",
                    color = TextPrimary,
                    fontWeight = FontWeight.Bold,
                    fontSize = 16.sp
                )
            }
        }

        Spacer(modifier = Modifier.height(12.dp))

        // Secondary action button: Edit Server
        OutlinedButton(
            onClick = onEditClick,
            border = ButtonDefaults.outlinedButtonBorder.copy(brush = Brush.horizontalGradient(listOf(BorderColor, BorderColor))),
            shape = RoundedCornerShape(10.dp),
            colors = ButtonDefaults.outlinedButtonColors(contentColor = TextSecondary),
            modifier = Modifier
                .fillMaxWidth()
                .height(50.dp)
        ) {
            Text(
                text = "Edit Server Settings",
                fontWeight = FontWeight.SemiBold,
                fontSize = 15.sp,
                color = AccentCyan
            )
        }
    }
}

