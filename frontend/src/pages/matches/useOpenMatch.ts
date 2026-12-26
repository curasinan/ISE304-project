import { useOutletContext } from 'react-router-dom'
import type { MatchDetail } from '../../api/types'

/** The match that MatchLayout has loaded. */
export const useOpenMatch = () => useOutletContext<MatchDetail>()
