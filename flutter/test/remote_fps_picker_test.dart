import 'package:flutter/material.dart';
import 'package:flutter_hbb/mobile/widgets/remote_fps_picker.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  for (final platform in [TargetPlatform.android, TargetPlatform.iOS]) {
    testWidgets('$platform preserves custom FPS and applies new limits', (
      tester,
    ) async {
      final saved = <int>[];
      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData(platform: platform),
          home: Scaffold(
            body: SizedBox(
              width: 240,
              child: RemoteFpsPicker(
                initial: 45,
                label: 'FPS',
                onChanged: (fps) async {
                  saved.add(fps);
                },
              ),
            ),
          ),
        ),
      );
      expect(find.text('FPS · 45'), findsOneWidget);
      for (final fps in [60, 90, 120, 30]) {
        await tester.tap(find.text('$fps'));
        await tester.pumpAndSettle();
        expect(find.text('FPS · $fps'), findsOneWidget);
      }
      expect(saved, [60, 90, 120, 30]);
    });
  }
}
