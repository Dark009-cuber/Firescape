import math
import time

import pygame as pg

from evac.config import check
from evac.recording import (
    drift_correct,
    set_host_backdrop,
    show_drift_target,
    start_trial_recording,
    stop_trial_recording,
)


def handle_quit_events(events):
    for event in events:
        if event.type == pg.QUIT:
            raise SystemExit
        if event.type == pg.KEYDOWN and event.key == pg.K_ESCAPE:
            raise SystemExit


def wrap_text(text, text_font, max_width):
    lines = []
    for paragraph in text.split("\n"):
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        current = words[0]
        for word in words[1:]:
            trial = f"{current} {word}"
            if text_font.size(trial)[0] <= max_width:
                current = trial
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines


def wait_for_space(session, title, subtitle="Нажмите пробел, чтобы продолжить"):
    screen = session.screen
    screen.fill("black")
    max_width = max(200, screen.get_width() - 80)
    lines = wrap_text(title, session.font, max_width)
    line_height = 42
    block_height = max(1, len(lines)) * line_height
    top = screen.get_height() // 2 - block_height // 2 - 10
    for i, line in enumerate(lines):
        rendered = session.font.render(line, True, "white")
        screen.blit(rendered, rendered.get_rect(center=(screen.get_width() // 2,
                                                         top + i * line_height)))
    hint = session.small_font.render(subtitle, True, "white")
    screen.blit(hint, hint.get_rect(center=(screen.get_width() // 2,
                                            top + block_height + 36)))
    pg.display.flip()
    while True:
        events = pg.event.get()
        handle_quit_events(events)
        if any(event.type == pg.KEYDOWN and event.key == pg.K_SPACE for event in events):
            return
        pg.time.wait(10)


def show_preview(session, plan, seconds, min_seconds=0):
    """Show the complete plan until Space is pressed or the timer expires.

    Returns (elapsed_seconds, ended_early).
    """
    screen = session.screen
    start = time.perf_counter()
    clock = pg.time.Clock()
    ended_early = False
    while time.perf_counter() - start < seconds:
        events = pg.event.get()
        handle_quit_events(events)
        elapsed = time.perf_counter() - start
        if elapsed >= min_seconds and any(
            event.type == pg.KEYDOWN and event.key == pg.K_SPACE for event in events
        ):
            ended_early = True
            break
        screen.fill("#111111")
        screen.blit(plan.preview_image, plan.preview_rect)
        pg.display.flip()
        clock.tick(60)
    return time.perf_counter() - start, ended_early


def draw_navigation_frame(session, plan, player, radius):
    screen = session.screen
    screen.fill("black")
    screen.blit(plan.image, plan.rect)
    pg.draw.circle(screen, (255, 255, 255), (round(player[0]), round(player[1])), round(radius), 1)
    veil = pg.Surface(screen.get_size(), pg.SRCALPHA)
    veil.fill((0, 0, 0, 255))
    visible = plan.sight_polygon(player, radius)
    pg.draw.polygon(veil, (0, 0, 0, 0), visible)
    screen.blit(veil, (0, 0))
    pg.draw.circle(screen, (255, 210, 40), (round(player[0]), round(player[1])), 5)
    pg.display.flip()


def run_navigation(session, plan, radius, speed, record=True, index=1):
    player = plan.clear_of_walls(plan.source_to_screen(plan.start))
    clock = pg.time.Clock()
    last_message = 0.0
    last_trajectory = 0.0
    start_time = time.perf_counter()
    trajectory_path = session.session_dir / f"trajectory_{index}.csv"
    trajectory_path.parent.mkdir(parents=True, exist_ok=True)
    trajectory = trajectory_path.open("w", encoding="utf-8", newline="")
    trajectory.write("time_s,x,y\n")
    _, _, start_x, start_y = plan.screen_to_source(player)
    trajectory.write(f"0.000,{start_x},{start_y}\n")
    trajectory.flush()

    try:
        while True:
            events = pg.event.get()
            handle_quit_events(events)
            dt = min(clock.tick(60) / 1000.0, 0.05)
            keys = pg.key.get_pressed()
            dx = float(keys[pg.K_RIGHT]) - float(keys[pg.K_LEFT])
            dy = float(keys[pg.K_DOWN]) - float(keys[pg.K_UP])
            length = math.hypot(dx, dy)
            if length:
                dx, dy = dx / length, dy / length
                travel_x = dx * speed * dt
                travel_y = dy * speed * dt
                steps = max(1, math.ceil(max(abs(travel_x), abs(travel_y)) / 0.5))
                step_x = travel_x / steps
                step_y = travel_y / steps
                for _ in range(steps):
                    candidate_x = (player[0] + step_x, player[1])
                    if plan.is_walkable(candidate_x):
                        player = candidate_x
                    candidate_y = (player[0], player[1] + step_y)
                    if plan.is_walkable(candidate_y):
                        player = candidate_y

            draw_navigation_frame(session, plan, player, radius)
            _, _, source_x, source_y = plan.screen_to_source(player)

            now = time.perf_counter()
            elapsed = now - start_time
            if elapsed - last_trajectory >= 0.1:
                trajectory.write(f"{elapsed:.3f},{source_x},{source_y}\n")
                trajectory.flush()
                last_trajectory = elapsed
            if record and session.eye is not None and now - last_message >= 0.1:
                check(session.eye.sendMessage(f"NAV_POS {source_x} {source_y}"))
                last_message = now

            goal_number = plan.exit_at(player)
            if goal_number is not None:
                elapsed = time.perf_counter() - start_time
                if elapsed > last_trajectory:
                    trajectory.write(f"{elapsed:.3f},{source_x},{source_y}\n")
                if record and session.eye is not None:
                    check(session.eye.sendMessage(f"EXIT_REACHED {goal_number}"))
                    check(session.eye.sendMessage(f"NAVIGATION_TIME {elapsed:.3f}"))
                return goal_number, elapsed
    finally:
        trajectory.close()


def run_plan(
    session, plan, index, count, preview_seconds, preview_min_seconds,
    radius, speed, record=True, training=False,
):
    wait_for_space(
        session,
        "Изучите план эвакуации, найдите ближайший к вам выход.\n"
        "Если хотите закончить осмотр раньше, нажмите пробел.",
        "Нажмите пробел, чтобы продолжить",
    )

    preview_backdrop = None
    if record:
        preview_backdrop = set_host_backdrop(session, plan, index, "preview")
    drift_correct(session)
    if session.eye is not None:
        show_drift_target(session)
    if record:
        start_trial_recording(
            session, plan, index, "FULL_MAP_PREVIEW_ON", "preview",
            image_name=preview_backdrop,
        )
        if training and session.eye is not None:
            check(session.eye.sendMessage("TRAINING"))
    try:
        preview_elapsed, ended_early = show_preview(
            session, plan, preview_seconds, preview_min_seconds
        )
        if record and session.eye is not None:
            marker = "PREVIEW_ENDED_BY_SPACE" if ended_early else "PREVIEW_TIMEOUT"
            check(session.eye.sendMessage(marker))
            check(session.eye.sendMessage(f"PREVIEW_TIME {preview_elapsed:.3f}"))
            check(session.eye.sendMessage("TRIAL_RESULT 0"))
    finally:
        if record:
            stop_trial_recording(session)

    wait_for_space(
        session,
        "Управляя стрелочками, приведите своего персонажа к ближайшему выходу в темноте",
        "Нажмите пробел, чтобы продолжить",
    )

    if record:
        start_trial_recording(session, plan, index, "NAVIGATION_ON", "navigation")
        if training and session.eye is not None:
            check(session.eye.sendMessage("TRAINING"))
    try:
        goal_number, elapsed = run_navigation(
            session, plan, radius, speed, record=record, index=index
        )
        if record and session.eye is not None:
            check(session.eye.sendMessage(f"TRIAL_RESULT 0; EXIT={goal_number}"))
    finally:
        if record:
            stop_trial_recording(session)

    next_hint = (
        "Нажмите пробел для следующей карты"
        if index < count
        else "Нажмите пробел, чтобы продолжить"
    )
    wait_for_space(
        session,
        f"Выход найден! Время: {elapsed:.1f} сек.",
        next_hint,
    )


def show_saving(session):
    screen = session.screen
    screen.fill("black")
    title = session.font.render("Сохраняю запись…", True, "white")
    screen.blit(title, title.get_rect(center=(screen.get_width() // 2, screen.get_height() // 2)))
    pg.display.flip()
    pg.event.pump()


def show_thanks(session):
    wait_for_space(
        session,
        "Спасибо за участие в эксперименте! Ваш опыт очень ценен для нас :)",
        "Нажмите пробел, чтобы открыть просмотр",
    )
