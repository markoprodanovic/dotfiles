return {
  {
    "folke/snacks.nvim",
    opts = function(_, opts)
      opts.dashboard = opts.dashboard or {}
      opts.dashboard.preset = opts.dashboard.preset or {}
      opts.dashboard.preset.header = require("art.hamlet")
      opts.dashboard.sections = {
        { section = "header" },
        { text = { { "Welcome Marko", hl = "SnacksDashboardDesc", align = "center" } } },
        { padding = 1 },
        { section = "startup" },
      }
      return opts
    end,
  },
}
