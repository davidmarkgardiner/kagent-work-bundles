# kagent v0.10.7 controller approval

For the board meeting, use the [one-page PDF](board-review/KAGENT-0107-CONTROLLER-RISK-SLIDE.pdf) or open the [HTML slide](board-review/KAGENT-0107-CONTROLLER-RISK-SLIDE.html) in a browser.

Download this folder with its files together and open the [controller review HTML](board-review/KAGENT-0107-BOARD-REVIEW.html) in a browser. It covers the controller finding, the existing restriction to approved agents, and the proposed Agent Gateway data-validation control.

Open the [native skills vulnerabilities HTML](board-review/KAGENT-0107-NATIVE-SKILLS.html) for the separate decision on skills-init and the full Go ADK. The initial rollout can omit native skills.

The laboratory evidence covers the public Linux amd64 image digests. Before relying on the proposed mitigation, match the workplace image digest and verify the effective routes and enforcement on the target cluster. Record which callers and inputs can reach the affected controller reader, and whether an approved path can bypass the check.

Use the [work-agent deployment and evidence checklist](WORK-AGENT-CONTROLLER-DATA-GUARD.md) to test whether the gateway control covers the controller data path.
