"""Generate both synthetic paper revisions with PyMuPDF alone."""

from pathlib import Path

import pymupdf as pdf

WINE = (0.48, 0.16, 0.22)
INK = (0.14, 0.12, 0.11)
GOLD = (0.72, 0.42, 0.17)
GRAY = (0.39, 0.37, 0.35)


def chart(page, revised):
    page.draw_rect((320, 70, 557, 210), color=None, fill=(0.98, 0.96, 0.92))
    for i, (name, value) in enumerate(
        zip(
            ["Open hall", "Doorway", "Corner", "Loading bay"],
            [18, 32, 41, 28] if revised else [18, 27, 34, 24],
            strict=True,
        )
    ):
        y = 95 + 29 * i
        page.insert_text((330, y), name, fontsize=9, color=INK)
        page.draw_rect((391, y - 9, 391 + value * 3, y + 1), color=None, fill=WINE if i else GOLD)
        page.insert_text((397 + value * 3, y), str(value), fontsize=9, color=INK)
    page.insert_text(
        (320, 226),
        "Fig. 1. Frames retained per minute by route segment.",
        fontname="tiit",
        fontsize=10,
        color=INK,
    )


def paragraphs(revised):
    yield [
        "#Abstract",
        "A delivery robot spends much of its route looking at the same corridor. We ask when a new image justifies the cost of a full perception pass. Our scheduler compares motion at the edge of the camera view with the turn predicted by the wheel encoders. On a simulated indoor route it reduces inference time by "
        + ("31%" if revised else "24%")
        + " while preserving the first observation of each crossing.",
        "#1   Motivation",
        "At a blind corner, the first useful view of a pedestrian can arrive between two scheduled frames. Raising the frame rate along the entire route is expensive. A more selective policy would spend its budget just before the robot turns.",
        "Consider a cart leaving a packing station. A stripe on the floor moves steadily through the image until the cart reaches the end of the aisle. There the stripe rotates, and a narrow view into the next aisle opens along one edge. "
        + (
            "This transition is visible even at low resolution. We use it to start a short burst of sampling. "
            if revised
            else ""
        )
        + "The same cue occurs when the cart reverses out of a lift.",
        "#2   Sampling policy",
        "We partition each frame into twelve vertical strips. For each strip we record the median horizontal displacement of tracked points. A wheel model supplies the expected displacement for a flat wall at the nominal range.",
        "The difference between these estimates measures how quickly the visible scene departs from the map. We use the "
        + ("median" if revised else "mean")
        + " residual over the last five frames to suppress vibration. A single bright reflection can otherwise trigger several unnecessary updates.",
        "The scheduler maintains a small reserve of unused frames. A turn releases the reserve in proportion to angular speed. During a straight run, the reserve fills at a constant rate until it reaches its limit.",
        "When the reserve is empty, the controller returns to periodic sampling. This fallback gives every part of the route a minimum observation rate and prevents a long turn from starving the next straight segment.",
        "#2.1   Calibration",
        "Before each run the robot faces a textured wall at two known distances. We estimate the camera offset from the apparent motion during a slow rotation. The same offset is then used for every route in the trial.",
    ]
    yield [
        "#3   Evaluation",
        "Our simulated building contains an open hall, a narrow doorway, a right turn and a loading bay. Each route starts at the same dock. A crossing target emerges from behind a partition at a time drawn independently for each trial.",
        "We replay the sensor stream twice, first with a fixed clock and then with the proposed scheduler. Both runs receive identical wheel readings and image timestamps. "
        + ("" if revised else "We discard runs with long pauses. ")
        + "The recorder logs the first frame in which the full target is visible.",
        "For each crossing we measure delay relative to a reference stream processed at the native camera rate. We count a miss if the target leaves the image before an inference pass completes.",
        "#3.1   Results",
        "Across "
        + ("120" if revised else "80")
        + " trials the largest shift in sampling occurs near the corner. The open hall consumes the smallest share of the budget because distant features move slowly through the outer strips.",
        "The doorway occupies only a few metres of the route but accounts for nearly a quarter of all bursts. Its two edges move in opposite directions as the robot approaches. The resulting residual persists until both edges leave the image.",
        "The loading bay presents a different pattern. Stacks of crates repeatedly hide and reveal the same target. In this setting a burst can end before the final crossing, leaving the controller dependent on its periodic fallback.",
        "#4   Limitations",
        "The model assumes a rigid camera mount and a level floor. A ramp changes the projected position of floor markings without a corresponding change in heading. These errors resemble the onset of a turn.",
        "All routes use the same camera and lens. A wider field of view could expose a crossing sooner but would also reduce the number of pixels available for tracking distant points.",
        "#5   Conclusion",
        "A small motion residual is enough to redistribute frames along an indoor route. The benefit is concentrated at partial occlusions, where the next observation can reveal a previously hidden path. "
        + ("Future trials will vary the camera height." if revised else ""),
    ]


def build(version):
    revised = version == 2
    with pdf.open() as doc:
        for number, blocks in enumerate(paragraphs(revised), 1):
            page = doc.new_page(width=600, height=800)
            page.insert_text(
                (43, 35),
                "FIELD ROBOTICS    /    SIMULATION",
                fontname="hebo",
                fontsize=9,
                color=WINE,
            )
            page.insert_text((218, 35), f"NOTE  04   /   {number}", fontsize=9, color=GRAY)
            page.draw_line((43, 45), (557, 45), color=GOLD)
            if number == 1:
                page.insert_text(
                    (43, 89),
                    "Adaptive Perception for Mobile Robots",
                    fontname="tibo",
                    fontsize=27,
                    color=INK,
                )
                page.insert_text(
                    (44, 115),
                    "M. Vale   /   Navigation Lab     -     Synthetic research paper",
                    fontsize=10,
                    color=GRAY,
                )
            else:
                chart(page, revised)
            x, y = 43, 154 if number == 1 else 77
            for block in blocks:
                heading = block.startswith("#")
                line = ""
                lines = []
                for word in block.lstrip("#").split():
                    if not revised and word == "displacement" and "horizontal" in line:
                        lines.append(line + " displace-")
                        line, word = "", "ment"
                    if pdf.get_text_length(line + " " + word, "tiro", 12) > 237:
                        lines.append(line)
                        line = ""
                    line = (line + " " + word).strip()
                for text_line in [*lines, line]:
                    if y > ((635 if number == 1 else 605) if x == 43 else 750) - (
                        22 if heading else 0
                    ):
                        if x == 320:
                            raise ValueError("Column overflow")
                        x, y = 320, 154 if number == 1 else 256
                    page.insert_text(
                        (x, y),
                        text_line,
                        fontname="tibo" if heading else "tiro",
                        fontsize=13 if heading else 12,
                        color=WINE if heading else INK,
                    )
                    y += 22 if heading else 17
                if not heading:
                    y += 9
        doc.save(Path(__file__).with_name(f"sample_v{version}.pdf"), deflate=True, no_new_id=True)


if __name__ == "__main__":
    build(1)
    build(2)
