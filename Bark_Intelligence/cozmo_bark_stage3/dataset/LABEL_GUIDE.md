# Label guide
Use one row per reviewed event-centred WAV clip. Prefer clips approximately one second long with the target event centred. For longer clips, the current feature extractor uses the centre one-second window; it does not scan the whole recording for the loudest/event segment. Trim and review clips before labelling. `label` must be `bark` or `non_bark`. Keep dog and session IDs stable and anonymized. Include non-bark categories in `notes`: `door_slam`, `vacuum`, `human_cough`, `child_shout`, `television`, `panting`, `growl`, `collar_tag`, `traffic`, `household_impact`.

For each bark event, optionally annotate likely context: door/visitor, owner departure/return, other animal, play/excitement, attention/frustration, alarm/startle, pain/discomfort, other, unsure. Context must be supported by observation/video/owner report; do not infer emotion as fact from audio alone.

Keep all windows from the same dog/session in one split. Never randomly split adjacent windows from the same recording between train and test.
