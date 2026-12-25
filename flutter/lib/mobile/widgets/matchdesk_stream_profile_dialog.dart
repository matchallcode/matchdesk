import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../common/matchdesk_stream_profile.dart';

class MatchDeskStreamProfileDialog extends StatefulWidget {
  const MatchDeskStreamProfileDialog({
    super.key,
    required this.profile,
    required this.androidHandoff,
    required this.translate,
    this.embedded = false,
    this.embeddedAndroid = false,
    this.bundledWindows = false,
  });

  final MatchDeskStreamProfile profile;
  final bool androidHandoff;
  final bool embedded;
  final bool embeddedAndroid;
  final bool bundledWindows;
  final String Function(String) translate;

  @override
  State<MatchDeskStreamProfileDialog> createState() =>
      _MatchDeskStreamProfileDialogState();
}

class _MatchDeskStreamProfileDialogState
    extends State<MatchDeskStreamProfileDialog> {
  late String? _resolution = widget.embedded ||
          MatchDeskStreamProfile.resolutions.contains(widget.profile.resolution)
      ? widget.profile.resolution
      : null;
  late bool? _swapCommandControl = widget.profile.swapCommandControl;
  late int? _fps = widget.profile.fps;
  late int? _bitrate = widget.profile.bitrate;
  late String? _codec = widget.profile.codec;
  late String? _displayMode = widget.profile.displayMode;
  late bool? _trackpad = widget.profile.trackpad;
  late bool? _swapButtons = widget.profile.swapButtons;
  late bool? _hdr = widget.profile.hdr;
  late bool? _yuv444 = widget.profile.yuv444;
  late bool _requirePrivacy = widget.profile.requirePrivacy;

  MatchDeskStreamProfile get _profile => MatchDeskStreamProfile(
        resolution: _resolution,
        swapCommandControl: _swapCommandControl,
        fps: _fps,
        bitrate: _bitrate,
        codec: _codec,
        displayMode: _displayMode,
        trackpad: _trackpad,
        swapButtons: _swapButtons,
        hdr: _hdr,
        yuv444: _yuv444,
        requirePrivacy: _requirePrivacy,
      );

  void _applyPreset(MatchDeskStreamProfile preset) {
    setState(() {
      _resolution = preset.resolution;
      _fps = preset.fps;
      _bitrate = preset.bitrate;
      _hdr = preset.hdr;
      _codec = preset.codec ?? _codec;
    });
  }

  String _tr(String value) => widget.translate(value);

  String _displayName(String mode) => _tr(switch (mode) {
        'fullscreen' => 'Fullscreen',
        'windowed' => 'Windowed',
        _ => 'Borderless',
      });

  String _onOff(bool enabled) => _tr(enabled ? 'Enable' : 'Disable');

  String _touchMode(bool trackpad) =>
      _tr(trackpad ? 'Trackpad mode' : 'Touch mode');

  String _codecName(String codec) => codec == 'auto' ? _tr('Auto') : codec;

  Widget _field<T>(
    String name,
    T? value,
    List<T> choices,
    String Function(T) label,
    ValueChanged<T?> changed,
  ) {
    final defaultLabel = Text(_tr('Default'));
    return Padding(
      padding: const EdgeInsets.only(top: 8),
      child: InputDecorator(
        decoration: InputDecoration(labelText: _tr(name)),
        child: DropdownButtonHideUnderline(
          child: DropdownButton<T>(
            value: value,
            hint: defaultLabel,
            isExpanded: true,
            items: [
              DropdownMenuItem<T>(child: defaultLabel),
              for (final choice in choices)
                DropdownMenuItem(value: choice, child: Text(label(choice))),
            ],
            onChanged: changed,
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final bitrates = widget.bundledWindows
        ? MatchDeskStreamProfile.windowsBitrates
        : MatchDeskStreamProfile.bitrates;
    final codecs =
        widget.embedded || widget.embeddedAndroid || widget.bundledWindows
            ? MatchDeskStreamProfile.codecs
            : MatchDeskStreamProfile.legacyCodecs;
    final resolutions = widget.embedded
        ? MatchDeskStreamProfile.embeddedResolutions
        : MatchDeskStreamProfile.resolutions;
    final frameRates = widget.embedded
        ? MatchDeskStreamProfile.embeddedFrameRates
        : MatchDeskStreamProfile.frameRates;
    return AlertDialog(
      insetPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 24),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
      scrollable: true,
      title: Text(_tr('Streaming settings')),
      content: SizedBox(
        width: 360,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(_tr(widget.androidHandoff
                ? 'Apply these settings in Moonlight on Android.'
                : 'These settings apply when MatchDesk starts Moonlight.')),
            if (widget.embedded ||
                widget.embeddedAndroid ||
                widget.bundledWindows)
              Wrap(
                spacing: 8,
                children: [
                  OutlinedButton(
                    onPressed: () =>
                        _applyPreset(MatchDeskStreamProfile.office),
                    child: Text(_tr('Office preset')),
                  ),
                  OutlinedButton(
                    onPressed: () => _applyPreset(MatchDeskStreamProfile.game),
                    child: Text(_tr('Game preset')),
                  ),
                  OutlinedButton(
                    onPressed: () => _applyPreset(MatchDeskStreamProfile.ultra),
                    child: Text(_tr('4K · 60 fps · 80 Mbps')),
                  ),
                  OutlinedButton(
                    onPressed: () => _applyPreset(MatchDeskStreamProfile.wide),
                    child: Text(_tr('2560×1600 · 120 fps · HEVC')),
                  ),
                ],
              ),
            _field(
                'Resolution',
                _resolution,
                resolutions,
                (v) => MatchDeskStreamProfile.resolutions.contains(v)
                    ? v
                    : mdResolutionLabel(v, translate: _tr),
                (v) => setState(() => _resolution = v)),
            _field('FPS', frameRates.contains(_fps) ? _fps : null, frameRates,
                (v) => v.toString(), (v) => setState(() => _fps = v)),
            _field(
                'Bitrate',
                bitrates.contains(_bitrate) ? _bitrate : null,
                bitrates,
                (v) => '${v ~/ 1000} Mbps',
                (v) => setState(() => _bitrate = v)),
            _field(
                'Codec',
                codecs.contains(_codec) ? _codec : null,
                codecs,
                _codecName,
                (v) => setState(() {
                      _codec = v;
                      if (v == 'H.264' &&
                          (widget.embedded || widget.bundledWindows)) {
                        _hdr = false;
                      }
                    })),
            if (widget.embedded || widget.bundledWindows) ...[
              _field(
                  'HDR',
                  _hdr,
                  const [true, false],
                  _onOff,
                  (v) => setState(() {
                        _hdr = v;
                        if (v == true && _codec == 'H.264') _codec = 'HEVC';
                      })),
              if (_hdr == true)
                Text(
                    _tr('HDR requires a 10-bit HEVC or AV1 stream and a compatible display.'),
                    style: Theme.of(context).textTheme.bodySmall),
            ],
            if (widget.bundledWindows)
              _field('YUV 4:4:4 (if supported)', _yuv444, const [true, false],
                  _onOff, (v) => setState(() => _yuv444 = v)),
            if (widget.embedded) ...[
              SwitchListTile.adaptive(
                contentPadding: EdgeInsets.zero,
                title: Text(_tr('Require host privacy')),
                subtitle: Text(_tr(
                    'Start streaming only when Sunshine confirms privacy.')),
                value: _requirePrivacy,
                onChanged: (v) => setState(() => _requirePrivacy = v),
              ),
              _field(
                  'Swap Command and Ctrl',
                  _swapCommandControl,
                  const [true, false],
                  _onOff,
                  (v) => setState(() => _swapCommandControl = v)),
            ],
            if (!widget.embedded) ...[
              if (!widget.androidHandoff && !widget.embeddedAndroid)
                _field(
                    'Display mode',
                    _displayMode,
                    MatchDeskStreamProfile.displayModes,
                    _displayName,
                    (v) => setState(() => _displayMode = v)),
              _field('Touch mode', _trackpad, const [true, false], _touchMode,
                  (v) => setState(() => _trackpad = v)),
            ],
            _field('Swap gamepad buttons', _swapButtons, const [true, false],
                _onOff, (v) => setState(() => _swapButtons = v)),
            if (widget.androidHandoff)
              TextButton.icon(
                icon: const Icon(Icons.copy_outlined),
                label: Text(_tr('Copy to clipboard')),
                onPressed: () => Clipboard.setData(
                  ClipboardData(
                      text: [
                    '${_tr('Resolution')}: ${_resolution ?? _tr('Default')}',
                    '${_tr('FPS')}: ${_fps ?? _tr('Default')}',
                    '${_tr('Bitrate')}: ${_bitrate == null ? _tr('Default') : '${_bitrate! ~/ 1000} Mbps'}',
                    '${_tr('Codec')}: ${_codec == null ? _tr('Default') : _codecName(_codec!)}',
                    '${_tr('Touch mode')}: ${_trackpad == null ? _tr('Default') : _touchMode(_trackpad!)}',
                    '${_tr('Swap gamepad buttons')}: ${_swapButtons == null ? _tr('Default') : _onOff(_swapButtons!)}',
                  ].join('\n')),
                ),
              ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: Text(_tr('Cancel')),
        ),
        FilledButton(
          onPressed: () => Navigator.pop(context, _profile),
          child: Text(_tr('Save')),
        ),
      ],
    );
  }
}
