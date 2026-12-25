import 'package:settings_ui/settings_ui.dart';

/// Use one grouped layout without overriding the app's native input platform.
class MobileSettingsList extends SettingsList {
  const MobileSettingsList({
    super.key,
    required super.sections,
    super.contentPadding,
    super.lightTheme,
    super.darkTheme,
  }) : super(platform: DevicePlatform.iOS);
}
