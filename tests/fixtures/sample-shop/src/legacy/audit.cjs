const path = require("node:path");

function audit(entry) {
  return path.join("audit", entry);
}

exports.audit = audit;
exports.purge = function (days) {
  return days;
};
