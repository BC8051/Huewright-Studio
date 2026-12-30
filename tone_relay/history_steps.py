"""Going through the steps of the history, one or many at once (3.2, 4-5).

`MainWindow.undo_history` and `redo_history` are one row of steps, for the session and for all photos: a step is what was
done at one time, and can have changed several of them. Ctrl+Z goes back by one, a click in the list of the steps by as many
as lie between. Both go through `_through_steps`: what a step brings with it beside its settings is said in one place, and a
move over twenty steps ends exactly where twenty single ones end. What lies in between is not drawn, not saved and not
written beside the photos."""
from .i18n import tr

MATCHES = frozenset({'match', 'reference_epoch', 'match_mode', 'fitted_mode', 'match_regions'})
DEVELOPS = frozenset({'raw', 'negative'})


def way(undone, redone, entry):
    """(forward, the steps to go through in their order) from where the history is to where `entry` is the last step that
    counts; None: before the first one. `undone`: undo_history, `redone`: redo_history (its last one comes next). None when
    the history does not have that step any more."""
    place = next((index for index, one in enumerate(undone) if one is entry), None)
    if entry is None or place is not None:
        return False, tuple(undone)[0 if entry is None else place + 1:][::-1]
    place = next((index for index, one in enumerate(redone) if one is entry), None)
    return None if place is None else (True, tuple(redone[place:])[::-1])


class HistorySteps:
    """Part of the main window."""
    parts_waiting = {}                      # photo -> (step, its match_revision): see _parts_again

    def _go_to_step(self, entry):
        """Go to where `entry` (of the history; None: before all of it) is the last step that counts."""
        if self.batch_job is not None:
            return
        self._let_go()
        self._commit_crop()                 # (can be a step of its own: what was undone is gone then, as with any new edit)
        self._finish_drag_edit()
        found = way(self.undo_history, self.redo_history, entry)
        if found is None:
            self._message('這個步驟已經不在了')
            return
        forward, steps = found
        if not steps:
            return
        if not forward and self._undo_can_cancel_match():       # (Ctrl+Z takes that back first)
            self._invalidate_match(self.current)
        for _ in steps:
            step = (self.redo_history if forward else self.undo_history).pop()
            (self.undo_history if forward else self.redo_history).append(step)
        self._through_steps(steps, forward)
        elsewhere = sum(bool(step.changes) and all(change.shot is not self.current for change in step.changes) for step in steps)
        text = f'已往後 {len(steps)} 步' if forward else f'已退回 {len(steps)} 步'
        self._message(tr(text) + (tr(f'，其中 {elsewhere} 步在其他照片') if elsewhere else ''))

    def _through_steps(self, steps, forward):
        """The settings of these steps, which are in the other part of the history already, and all that goes with them."""
        from .desktop import PhotoChange
        former, marked, edited = {}, {}, {}
        for step in steps:
            for change in step.changes:
                shot, settings = change.shot, change.after if forward else change.before
                if settings.keys() & MATCHES:
                    self._invalidate_match(shot)
                for name, value in settings.items():
                    former.setdefault(shot, {}).setdefault(name, getattr(shot, name))
                    setattr(shot, name, value)
                if change.after.keys() & DEVELOPS:
                    shot.reference_epoch = -1       # (as `_reload_changed_development`; a later step can say otherwise)
                    self._invalidate_match(shot)
                (marked if 'catalog_mark' in change.after else {})[shot] = None
                (edited if change.after.keys() - {'catalog_mark'} else {})[shot] = None
        self._mark_saved(edited)
        # A photo is developed again when what it is developed with is another now than before the first of the steps.
        develops = [PhotoChange(shot, {name: values[name] for name in names}, {name: getattr(shot, name) for name in names})
                    for shot, values in former.items() if (names := [name for name in DEVELOPS & values.keys()
                                                                     if values[name] != getattr(shot, name)])]
        epochs = {change.shot: change.shot.reference_epoch for change in develops}
        self._reload_changed_development(develops)
        for shot, epoch in epochs.items():
            shot.reference_epoch = epoch
        if marked:                              # (a rating, a flag or a tag)
            self._marks_changed(marked)
        # The photo that is shown stays when any of the steps was on it, or on one that is selected (a paste onto several: they
        # stay selected). Else the last one that was passed is shown.
        seen = (self.current, *self._selected_photos())
        if not any(change.shot is shot for step in steps for change in step.changes for shot in seen):
            shown = next((change.shot for step in reversed(steps) for change in step.changes
                          if change.shot.entry.listWidget() is self.list), None)
            if shown is not None:
                self.list.setCurrentItem(shown.entry)
        self._sync()
        if self.current is not None and edited:
            if self.current.portrait.in_use:
                self._request_detection()
            self._queue_preview(1)
        if forward:
            self._parts_again(steps)
        for step in steps:
            self._moved_stepped(step, forward)
        self._copies_stepped(steps)
        self._albums_stepped(steps, forward)

    def _parts_again(self, steps):
        """Redo has brought back a choice of parts of the person whose match may never have been fitted for them: it is fitted
        now, unless a later one of the steps has changed the match again; of a photo that is not shown, when it is shown."""
        last = {}
        for step in steps:
            for change in step.changes:
                if 'match_regions' in change.after:
                    last[change.shot] = step
                elif change.after.keys() & (MATCHES | DEVELOPS):
                    last.pop(change.shot, None)
        self.parts_waiting = {shot: (step, shot.match_revision) for shot, step in last.items() if shot.match_regions}
        self._parts_shown()

    def _parts_shown(self):
        """The photo that is shown now, if it still waits for that."""
        shot = self.current
        step, revision = self.parts_waiting.get(shot, (None, None))
        if step is None:
            return
        if revision != shot.match_revision:         # (another match since)
            del self.parts_waiting[shot]
        elif shot.photo is not None:
            del self.parts_waiting[shot]
            self._fit_parts(step)
