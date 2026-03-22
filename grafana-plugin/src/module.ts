import { AppPlugin, PluginExtensionPoints } from '@grafana/data';
import { AskClaudeModal } from './components/AskClaudeModal';

export const plugin = new AppPlugin()
  .addLink({
    title: 'Ask Claude Code',
    description: 'Ask Claude Code about this panel',
    targets: [PluginExtensionPoints.DashboardPanelMenu],
    category: 'AI',

    onClick: (_event, { openModal, context }) => {
      openModal({
        title: 'Ask Claude Code',
        width: 640,
        body: ({ onDismiss }) =>
          AskClaudeModal({
            context: context as Record<string, any>,
            onDismiss: onDismiss ?? (() => {}),
          }),
      });
    },
  });
