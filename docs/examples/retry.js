const { setTimeout: wait } = require('node:timers/promises');
const { types: { responseErrorCodes: codes } } = require('cassandra-driver');

function busy(error) {
  if (error.innerErrors) {
    const causes = Object.values(error.innerErrors);
    return causes.length > 0 && causes.every(busy);
  }
  if (error.code === codes.readFailure) {
    const reasons = Object.values(error.reasons || {});
    return reasons.length > 0 && reasons.every(reason => reason === 506);
  }
  return error.code === codes.overloaded;
}

module.exports = async function retryRead(read) {
  for (let attempt = 0; ; attempt++) {
    try {
      return await read();
    } catch (error) {
      if (attempt >= 2 || !busy(error)) throw error;
      await wait((50 + 50 * Math.random()) * 2 ** attempt);
    }
  }
};
