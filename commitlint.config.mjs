// 提交信息校验，由 husky 的 commit-msg 钩子调用。
// 宽松口径：沿用「type(scope)：中文描述」的习惯，全角「：」和半角「:」都认，
// 标题不限长度（本项目习惯把一次改动写成一条长标题）。
// 真正卡的只有两件事：type 必须在白名单里、描述不能为空。
export default {
  extends: ['@commitlint/config-conventional'],
  parserPreset: {
    parserOpts: {
      // 与默认的差别：冒号允许全角；冒号后不强制空格
      headerPattern: /^(\w+)(?:\(([^()]*)\))?!?[:：]\s*(.+)$/,
      headerCorrespondence: ['type', 'scope', 'subject'],
    },
  },
  rules: {
    'type-empty': [2, 'never'],
    'type-enum': [
      2,
      'always',
      [
        'feat',
        'fix',
        'refactor',
        'docs',
        'test',
        'chore',
        'style',
        'perf',
        'build',
        'ci',
        'revert',
        'wip',
      ],
    ],
    'subject-empty': [2, 'never'],
    // 中文描述常混英文，大小写检查没意义；scope 不强制
    'subject-case': [0],
    'scope-empty': [0],
    'header-max-length': [0],
    'body-max-line-length': [0],
    'footer-max-line-length': [0],
    'body-leading-blank': [1, 'always'],
    'footer-leading-blank': [1, 'always'],
  },
}
