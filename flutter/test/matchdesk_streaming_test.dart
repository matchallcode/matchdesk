import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_hbb/common/matchdesk_stream_profile.dart';
import 'package:flutter_hbb/common/matchdesk_streaming.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_hbb/mobile/widgets/matchdesk_stream_profile_dialog.dart';

void main() {
  final binding = TestWidgetsFlutterBinding.ensureInitialized();
  const embeddedChannel = MethodChannel('rustdesk/moonlight');
  const androidChannel = MethodChannel('matchdesk/moonlight-launcher');
  const androidEmbeddedChannel =
      MethodChannel('com.maximora.matchdesk/moonlight');

  tearDown(() {
    debugDefaultTargetPlatformOverride = null;
    final messenger = binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(embeddedChannel, null);
    messenger.setMockMethodCallHandler(androidChannel, null);
    messenger.setMockMethodCallHandler(androidEmbeddedChannel, null);
  });

  testWidgets('Office preset saves a 1080p60 SDR profile', (tester) async {
    MatchDeskStreamProfile? saved;
    await tester.pumpWidget(MaterialApp(home: Builder(builder: (context) {
      return Scaffold(
        body: TextButton(
          onPressed: () async {
            saved = await showDialog<MatchDeskStreamProfile>(
              context: context,
              builder: (_) => MatchDeskStreamProfileDialog(
                profile: const MatchDeskStreamProfile(
                  resolution: '3840x2160',
                  fps: 120,
                ),
                androidHandoff: false,
                translate: (key) => key,
                embedded: true,
              ),
            );
          },
          child: const Text('Configure'),
        ),
      );
    })));

    await tester.tap(find.text('Configure'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Office preset'));
    await tester.tap(find.text('Save'));
    await tester.pumpAndSettle();

    final profile = MatchDeskStreamProfile.fromJson(saved?.toJson());
    expect(profile.embeddedArguments(), {
      'resolution': '1920x1080',
      'fps': 60,
      'bitrate': 20000,
      'hdr': false,
    });
  });

  testWidgets('advanced settings are limited to the active player',
      (tester) async {
    for (final player in ['ios', 'windows', 'android', 'external']) {
      await tester.pumpWidget(MaterialApp(
        home: MatchDeskStreamProfileDialog(
          key: ValueKey(player),
          profile: const MatchDeskStreamProfile(
              codec: 'AV1', hdr: true, bitrate: 200000),
          androidHandoff: false,
          embedded: player == 'ios',
          embeddedAndroid: player == 'android',
          bundledWindows: player == 'windows',
          translate: (label) => label,
        ),
      ));
      await tester.pumpAndSettle();
      for (final label in [
        'Office preset',
        'Game preset',
        '4K · 60 fps · 80 Mbps',
        '2560×1600 · 120 fps · HEVC',
      ]) {
        expect(find.text(label),
            player == 'external' ? findsNothing : findsOneWidget);
      }
      expect(find.text('YUV 4:4:4 (if supported)'),
          player == 'windows' ? findsOneWidget : findsNothing);
      expect(find.text('HDR'),
          ['windows', 'ios'].contains(player) ? findsOneWidget : findsNothing);
      expect(find.text('AV1'),
          player == 'external' ? findsNothing : findsOneWidget);
      expect(find.text('200 Mbps'),
          player == 'windows' ? findsOneWidget : findsNothing);
      expect(tester.takeException(), isNull);
    }
  });

  test('Game preset persists its 120 FPS SDR target', () {
    final saved = MatchDeskStreamProfile.game.toJson();
    expect(MatchDeskStreamProfile.fromJson(saved).embeddedArguments(), {
      'resolution': '1920x1080',
      'fps': 120,
      'bitrate': 40000,
      'hdr': false,
    });
  });

  test('Android starts the embedded player with settings for the selected PC',
      () async {
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    MethodCall? launch;
    final messenger = binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(androidEmbeddedChannel, (call) async {
      if (call.method == 'available') return true;
      launch = call;
      return true;
    });
    messenger.setMockMethodCallHandler(androidChannel,
        (_) async => fail('Embedded playback must stay in MatchDesk.'));

    await MatchDeskStreaming.open(
      host: '100.70.8.9',
      labels: {'back': '返回'},
      profile: const MatchDeskStreamProfile(
        resolution: '1920x1080',
        fps: 90,
        bitrate: 40000,
        codec: 'H.264',
      ),
    );
    expect(launch?.method, 'openStream');
    expect(launch?.arguments, {
      'address': '100.70.8.9',
      'width': 1920,
      'height': 1080,
      'fps': 90,
      'bitrateMbps': 40,
      'codec': 'h264',
    });
  });

  test('Android surfaces embedded errors without opening another app',
      () async {
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    final messenger = binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(androidEmbeddedChannel, (call) async {
      if (call.method == 'available') return true;
      throw PlatformException(code: 'embedded_player_failed');
    });
    messenger.setMockMethodCallHandler(androidChannel,
        (_) async => fail('An embedded error must never trigger handoff.'));

    await expectLater(
      MatchDeskStreaming.open(host: 'gaming-pc.local'),
      throwsA(isA<PlatformException>()
          .having((error) => error.code, 'code', 'embedded_player_failed')),
    );
  });

  test('Android forwards the selected host to the installed Moonlight launcher',
      () async {
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    MethodCall? launch;
    binding.defaultBinaryMessenger.setMockMethodCallHandler(androidChannel,
        (call) async {
      launch = call;
      return null;
    });

    expect(await MatchDeskStreaming.isAvailable(), isTrue);
    await MatchDeskStreaming.open(host: '100.70.8.9');
    expect(launch?.method, 'open');
    expect(launch?.arguments, {'host': '100.70.8.9'});
  });

  test('desktop rejects option-like hosts before opening Moonlight', () async {
    debugDefaultTargetPlatformOverride = TargetPlatform.windows;

    await expectLater(
      MatchDeskStreaming.open(host: '--help'),
      throwsA(isA<PlatformException>()
          .having((error) => error.code, 'code', 'invalid_host')),
    );
  });

  test('Windows prefers the bundled player and retains installed fallbacks',
      () {
    expect(
      MatchDeskStreaming.windowsMoonlightExecutables(
        r'D:\Portable Apps\MatchDesk\rustdesk.exe',
        {
          'ProgramW6432': r'C:\Program Files',
          'ProgramFiles': r'C:\Program Files',
          'ProgramFiles(x86)': r'C:\Program Files (x86)',
        },
      ),
      [
        r'D:\Portable Apps\MatchDesk\moonlight\Moonlight.exe',
        r'C:\Program Files\Moonlight Game Streaming\Moonlight.exe',
        r'C:\Program Files (x86)\Moonlight Game Streaming\Moonlight.exe',
      ],
    );
  });

  test('desktop profile translates overrides without changing global settings',
      () {
    final profile = MatchDeskStreamProfile.fromJson({
      'resolution': '2560x1440',
      'fps': 90,
      'bitrate': 40000,
      'codec': 'HEVC',
      'displayMode': 'windowed',
      'trackpad': false,
      'swapButtons': true,
    });
    expect(profile.desktopArguments(), [
      '--resolution',
      '2560x1440',
      '--fps',
      '90',
      '--bitrate',
      '40000',
      '--video-codec',
      'HEVC',
      '--display-mode',
      'windowed',
      '--no-touchscreen-trackpad',
      '--swap-gamepad-buttons',
    ]);
    expect(MatchDeskStreamProfile.fromJson(profile.toJson()).toJson(),
        profile.toJson());
    expect(const MatchDeskStreamProfile().desktopArguments(), isEmpty);
  });

  test('malformed persisted stream preferences do not become CLI arguments',
      () {
    final profile = MatchDeskStreamProfile.fromJson({
      'resolution': '--help',
      'fps': '60',
      'codec': 'AV1 --help',
      'displayMode': false,
      'swapButtons': 1,
      'trackpad': true,
    });
    expect(profile.toJson(), {'trackpad': true});
    expect(profile.desktopArguments(), ['--touchscreen-trackpad']);
  });

  test('iOS forwards per-host physical keyboard and gamepad mappings',
      () async {
    debugDefaultTargetPlatformOverride = TargetPlatform.iOS;
    MethodCall? launch;
    binding.defaultBinaryMessenger.setMockMethodCallHandler(embeddedChannel,
        (call) async {
      launch = call;
      return null;
    });

    final profile = MatchDeskStreamProfile.fromJson({
      'swapCommandControl': true,
      'swapButtons': false,
    });
    await MatchDeskStreaming.open(host: 'windows.local', profile: profile);

    expect(launch?.arguments, {
      'host': 'windows.local',
      'streamProfile': {'swapCommandControl': true, 'swapButtons': false},
    });
  });

  test('iOS requests host privacy only for the PC that requires it', () async {
    debugDefaultTargetPlatformOverride = TargetPlatform.iOS;
    final launches = <Object?>[];
    binding.defaultBinaryMessenger.setMockMethodCallHandler(embeddedChannel,
        (call) async {
      launches.add(call.arguments);
      return null;
    });

    final required = MatchDeskStreamProfile.fromJson({'requirePrivacy': true});
    await MatchDeskStreaming.open(host: 'protected.local', profile: required);
    await MatchDeskStreaming.open(host: 'stock.local');

    expect(required.toJson(), {'requirePrivacy': true});
    expect(launches, [
      {
        'host': 'protected.local',
        'streamProfile': {'requirePrivacy': true},
      },
      {'host': 'stock.local'},
    ]);
  });

  test('iOS keeps using the built-in Tailnet route when selected', () async {
    debugDefaultTargetPlatformOverride = TargetPlatform.iOS;
    MethodCall? launch;
    binding.defaultBinaryMessenger.setMockMethodCallHandler(embeddedChannel,
        (call) async {
      if (call.method == 'available') return true;
      launch = call;
      return null;
    });

    expect(await MatchDeskStreaming.isAvailable(), isTrue);
    await MatchDeskStreaming.open(host: '100.70.8.9', useTailnet: true);
    expect(launch?.method, 'open');
    expect(launch?.arguments, {'host': '100.70.8.9', 'useTailnet': true});
  });

  test('open forwards localized stream labels when supplied on iOS', () async {
    debugDefaultTargetPlatformOverride = TargetPlatform.iOS;
    final launches = <MethodCall>[];
    binding.defaultBinaryMessenger.setMockMethodCallHandler(embeddedChannel,
        (call) async {
      launches.add(call);
      return null;
    });

    await MatchDeskStreaming.open(host: 'pc.local', labels: {'back': '返回'});
    await MatchDeskStreaming.open(
      host: '100.70.8.9',
      useTailnet: true,
      labels: {'back': '返回'},
    );
    await MatchDeskStreaming.open(host: 'pc.local', labels: const {});

    expect(launches.map((call) => call.method), ['open', 'open', 'open']);
    expect(launches.map((call) => call.arguments), [
      {
        'host': 'pc.local',
        'labels': {'back': '返回'},
      },
      {
        'host': '100.70.8.9',
        'useTailnet': true,
        'labels': {'back': '返回'},
      },
      {'host': 'pc.local'},
    ]);
  });

  test('iOS sends only supported per-device stream overrides', () async {
    debugDefaultTargetPlatformOverride = TargetPlatform.iOS;
    final launches = <Object?>[];
    binding.defaultBinaryMessenger.setMockMethodCallHandler(embeddedChannel,
        (call) async {
      launches.add(call.arguments);
      return null;
    });

    await MatchDeskStreaming.open(
      host: '100.70.8.9',
      useTailnet: true,
      profile: const MatchDeskStreamProfile(
        resolution: '3840x2160',
        fps: 120,
        bitrate: 40000,
        codec: 'HEVC',
        displayMode: 'windowed',
        hdr: true,
      ),
    );
    await MatchDeskStreaming.open(
      host: 'windows.local',
      profile: const MatchDeskStreamProfile(
        resolution: 'unsupported',
        fps: 90,
        bitrate: -1,
      ),
    );

    expect(launches, [
      {
        'host': '100.70.8.9',
        'useTailnet': true,
        'streamProfile': {
          'resolution': '3840x2160',
          'fps': 120,
          'bitrate': 40000,
          'codec': 'HEVC',
          'hdr': true,
        },
      },
      {'host': 'windows.local'},
    ]);
  });
}
