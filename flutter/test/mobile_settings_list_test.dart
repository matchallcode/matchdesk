import 'package:flutter/cupertino.dart' show CupertinoSwitch;
import 'package:flutter/material.dart';
import 'package:flutter_hbb/mobile/widgets/mobile_settings_list.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:settings_ui/settings_ui.dart';

void main() {
  testWidgets('Android settings use the same grouped switches as iOS',
      (tester) async {
    Rect? first;
    for (final platform in [TargetPlatform.iOS, TargetPlatform.android]) {
      bool? toggled;
      await tester.pumpWidget(MaterialApp(
        key: ValueKey(platform),
        theme: ThemeData(platform: platform),
        home: Scaffold(
          body: MobileSettingsList(sections: [
            SettingsSection(tiles: [
              SettingsTile.switchTile(
                title: const Text('Enable hardware codec'),
                initialValue: false,
                onToggle: (value) => toggled = value,
              ),
            ]),
          ]),
        ),
      ));
      await tester.pumpAndSettle();
      final control = find.byType(CupertinoSwitch);
      expect(control, findsOneWidget);
      first ??= tester.getRect(control);
      expect(tester.getRect(control), first);
      await tester.tap(control);
      await tester.pumpAndSettle();
      expect(toggled, isTrue);
    }
  });
}
