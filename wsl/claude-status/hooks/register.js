export function register(on) {
  on('turn.complete', async ($, event, next) => {
    const result = await next(event)
    // Declining a permission with Esc ends with reason=answer and no visible
    // answer, not isAborted. Clear that ended main turn's stale waiting state.
    const endedWithoutAnswer = event.reason === 'answer' && event.answer === ''
    if (!event.agentId && (event.isAborted || endedWithoutAnswer)) {
      const home = await $.env.get('HOME')
      await $.process.run([home + '/.local/bin/bootstrap-notify', 'clear'])
    }
    return result
  })
}
