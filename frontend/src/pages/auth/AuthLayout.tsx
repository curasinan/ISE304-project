import { Outlet } from 'react-router-dom'
import { Logo } from '../../components/Logo'
import { PitchOutline } from '../../components/PitchOutline'

const FEATURES = [
  'xG, possession, PPDA, field tilt and pass networks',
  'AI analyst grounded in your match data',
  'Post-match and scouting reports as PDF',
]

export function AuthLayout() {
  return (
    <div className="flex min-h-screen flex-col bg-white md:flex-row">
      <section className="relative overflow-hidden bg-pitch-950 p-6 text-white md:w-1/2 md:p-12 lg:w-3/5 lg:p-16">
        <Logo />
        <div className="relative z-10 hidden max-w-xl md:mt-24 md:block">
          <h2 className="text-3xl leading-tight font-bold lg:text-4xl">
            Professional match analysis for teams without an analyst.
          </h2>
          <p className="mt-4 leading-relaxed text-white/70">
            Import a match, see the tactical metrics on an interactive pitch and ask the AI analyst why the game went
            the way it did. Every answer shows the statistics behind it.
          </p>
          <ul className="mt-8 space-y-3 text-white/85">
            {FEATURES.map((feature) => (
              <li key={feature} className="flex items-center gap-3">
                <span className="size-2 shrink-0 rounded-full bg-brand-400" />
                {feature}
              </li>
            ))}
          </ul>
        </div>
        <PitchOutline className="absolute top-[780px] left-[35%] hidden w-[110%] text-white/20 md:block lg:top-[600px]" />
      </section>
      <main className="flex flex-1 items-center justify-center p-6">
        <div className="w-full max-w-md">
          <Outlet />
        </div>
      </main>
    </div>
  )
}
