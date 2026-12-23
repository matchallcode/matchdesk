import 'package:flutter/material.dart';

/// Changes the frame limit without applying a resolution or quality preset.
class RemoteFpsPicker extends StatefulWidget {
  final int initial;
  final String label;
  final Future<void> Function(int fps) onChanged;

  const RemoteFpsPicker({
    super.key,
    required this.initial,
    required this.label,
    required this.onChanged,
  });

  @override
  State<RemoteFpsPicker> createState() => _RemoteFpsPickerState();
}

class _RemoteFpsPickerState extends State<RemoteFpsPicker> {
  late int selected = widget.initial;
  bool saving = false;

  Future<void> select(int fps) async {
    if (saving) return;
    setState(() => saving = true);
    try {
      await widget.onChanged(fps);
      if (mounted) setState(() => selected = fps);
    } finally {
      if (mounted) setState(() => saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final choices = {30, 60, 90, 120, selected}.toList()..sort();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          '${widget.label} · $selected',
          style: Theme.of(context).textTheme.titleSmall,
        ),
        Wrap(
          spacing: 6,
          children: [
            for (final fps in choices)
              ChoiceChip(
                label: Text('$fps'),
                showCheckmark: false,
                selected: selected == fps,
                onSelected: saving ? null : (_) => select(fps),
              ),
          ],
        ),
      ],
    );
  }
}
